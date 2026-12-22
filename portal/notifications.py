"""Notifications: messages to students and staff, shown in the portal and sent by email."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, mailer, security
from .records import Invalid, clean_text
from .timetable import chosen_class, editor_name

bp = Blueprint("notifications", __name__)
AUDIENCES = {"class": "A class", "pick": "Selected students", "students": "All students", "faculty": "Faculty",
             "everyone": "Everyone"}
FACULTY_AUDIENCES = ("class", "pick")  # only the admin can write to the whole college


def send(title, body, students=(), faculty=(), link="", details=None, email=True, automatic=False):
    """Store a message for each person and queue its email. The caller commits, then calls mailer.wake().

    `students` and `faculty` are rows with id and email. `details` maps a student id to text
    that is personal to that student and replaces the body for them.
    """
    message_id = db.insert("messages", {
        "title": title, "body": body, "link": link, "sender_id": g.user["id"],
        "sent_by": "Automatic" if automatic else editor_name(), "created_at": db.now()})
    by_email = email and mailer.ready()

    def row(person, column):
        status = "none" if not by_email else "queued" if person["email"] else "missing"
        return {"message_id": message_id, column: person["id"], "email": person["email"], "email_status": status,
                "detail": (details or {}).get(person["id"], "") if column == "student_id" else ""}
    for person in students:
        db.insert("recipients", row(person, "student_id"))
    for person in faculty:
        db.insert("recipients", row(person, "faculty_id"))
    return message_id


def _me():
    """The recipient column and id for the signed-in person. Admins only send."""
    if g.user["role"] == "admin":
        return None
    table = "students" if g.user["role"] == "student" else "faculty"
    person = db.one(f"SELECT id FROM {table} WHERE user_id = ?", g.user["id"])
    return ("student_id" if table == "students" else "faculty_id", person["id"]) if person else None


def unread_count():
    me = _me() if g.get("user") else None
    return db.one(f"SELECT COUNT(*) n FROM recipients WHERE {me[0]} = ? AND read_at = ''", me[1])["n"] if me else 0


def inbox(limit=100):
    me = _me()
    if not me:
        return []
    return db.rows(
        "SELECT r.id, r.read_at, m.title, COALESCE(NULLIF(r.detail, ''), m.body) text, m.link, m.sent_by, m.created_at"
        f" FROM recipients r JOIN messages m ON m.id = r.message_id WHERE r.{me[0]} = ?"
        " ORDER BY m.id DESC LIMIT ?", me[1], limit)


def sent(limit=100):
    """Messages sent: an admin sees all of them, faculty see their own."""
    return db.rows(
        "SELECT m.*, COUNT(r.id) people, SUM(r.read_at <> '') seen, SUM(r.email_status = 'sent') emailed,"
        " SUM(r.email_status = 'queued') queued, SUM(r.email_status = 'failed') failed"
        " FROM messages m LEFT JOIN recipients r ON r.message_id = m.id WHERE ? = 'admin' OR m.sender_id = ?"
        " GROUP BY m.id ORDER BY m.id DESC LIMIT ?", g.user["role"], g.user["id"], limit)


@bp.get("/notifications")
@security.role_required()
def index():
    items = inbox()
    me = _me()
    if me and any(not i["read_at"] for i in items):
        db.get_db().execute(f"UPDATE recipients SET read_at = ? WHERE {me[0]} = ? AND read_at = ''", (db.now(), me[1]))
        db.get_db().commit()
    staff = g.user["role"] != "student"
    return render_template("notifications.html", items=items, sent=sent() if staff else [],
                           mail_ready=mailer.ready(), mail_error=db.setting("mail_error") if staff else "")


def _get_sent(message_id):
    message = db.one("SELECT * FROM messages WHERE id = ?", message_id) or abort(404)
    if g.user["role"] != "admin" and message["sender_id"] != g.user["id"]:
        abort(403)
    return message


@bp.get("/notifications/sent/<int:message_id>")
@security.staff_required
def detail(message_id):
    message = _get_sent(message_id)
    people = db.rows(
        "SELECT r.*, COALESCE(s.name, f.name) name, COALESCE(s.reg_no, 'Faculty') code FROM recipients r"
        " LEFT JOIN students s ON s.id = r.student_id LEFT JOIN faculty f ON f.id = r.faculty_id"
        " WHERE r.message_id = ? ORDER BY r.faculty_id IS NULL, code, name", message_id)
    return render_template("notification.html", msg=message, people=people,
                           failed=sum(p["email_status"] == "failed" for p in people))


@bp.post("/notifications/sent/<int:message_id>/retry")
@security.staff_required
def retry(message_id):
    _get_sent(message_id)
    db.get_db().execute("UPDATE recipients SET email_status = 'queued', tries = 0 WHERE message_id = ?"
                        " AND email_status = 'failed'", (message_id,))
    db.get_db().commit()
    mailer.wake()
    flash("The failed emails will be tried again.", "ok")
    return redirect(url_for("notifications.detail", message_id=message_id))


def _ids(name):
    return {int(v) for v in request.form.getlist(name) if v.isdigit()}


def _recipients(to):
    """Work out who a message goes to. Returns (students, faculty)."""
    everyone = db.rows("SELECT id, reg_no, email FROM students ORDER BY reg_no") if to != "faculty" else []
    staff = db.rows("SELECT id, email FROM faculty ORDER BY name") if to in ("faculty", "everyone") else []
    if to in ("class", "pick"):
        wanted = _ids("student")
        everyone = [s for s in everyone if s["id"] in wanted]
    elif to == "faculty":
        wanted = _ids("faculty")
        staff = [f for f in staff if f["id"] in wanted]
    if not everyone and not staff:
        raise Invalid("Choose at least one person to send this to.")
    return everyone, staff


@bp.route("/notifications/new", methods=["GET", "POST"])
@security.staff_required
def new():
    audiences = {k: v for k, v in AUDIENCES.items() if g.user["role"] == "admin" or k in FACULTY_AUDIENCES}
    to = request.values.get("to", "class")
    if to not in audiences:
        abort(403 if to in AUDIENCES else 400)
    chosen = chosen_class() if to == "class" else None
    status = 200
    if request.method == "POST":
        try:
            title = " ".join(clean_text(request.form.get("title"), 120).split())
            body = clean_text(request.form.get("body"), 4000)
            if not title or not body:
                raise Invalid("Enter a subject and a message.")
            students, faculty = _recipients(to)
            message_id = send(title, body, students, faculty, email=bool(request.form.get("email")))
            db.get_db().commit()
            mailer.wake()
            count = len(students) + len(faculty)
            flash(f"Sent to {count} {'person' if count == 1 else 'people'}.", "ok")
            return redirect(url_for("notifications.detail", message_id=message_id))
        except Invalid as error:
            db.get_db().rollback()
            flash(str(error), "error")
            status = 400
    people = []
    if chosen:
        people = db.rows("SELECT id, reg_no code, name, email FROM students WHERE department = ? AND year = ?"
                         " AND section = ? ORDER BY reg_no", *chosen)
    elif to == "pick":
        people = db.rows("SELECT id, reg_no code, name, email FROM students ORDER BY name, reg_no")
    elif to == "faculty":
        people = db.rows("SELECT id, department code, name, email FROM faculty ORDER BY department, name")
    if request.method == "POST":
        ticked = _ids("faculty" if to == "faculty" else "student")
    elif to == "pick":  # starts empty, or with the student whose page the sender came from
        ticked = {p["id"] for p in people if p["code"] == request.args.get("reg")}
    else:
        ticked = {p["id"] for p in people}
    return render_template("notification_new.html", audiences=audiences, to=to, chosen=chosen, people=people,
                           ticked=ticked, data=request.values, departments=db.departments(),
                           mail_ready=mailer.ready()), status
