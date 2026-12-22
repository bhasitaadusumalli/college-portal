"""Role-specific home pages and the admin settings page."""
import re
import sqlite3
from datetime import date, datetime

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from . import db, mailer, security
from .attendance import college_attendance, rules, student_attendance, taken_on
from .notifications import inbox, sent
from .records import Invalid, clean_email, clean_text, squash
from .marks import college_summary, configured_exams, overall_marks, pass_percent, recent_sheets, student_report
from .students import class_counts
from .timetable import class_entries, own_student

bp = Blueprint("admin", __name__)


@bp.get("/")
@security.role_required()
def dashboard():
    today = datetime.now().strftime("%A")
    periods = db.active_periods()
    if g.user["role"] == "student":
        student = own_student()
        entries = class_entries((student["department"], student["year"], student["section"]))
        report = student_report(student["id"])
        overall = overall_marks(student["id"])
        return render_template("home_student.html", s=student, today=today, periods=periods, entries=entries,
                               report=report, average=overall["percent"] if overall["max"] else None,
                               att=student_attendance(student["id"]), inbox=inbox(5))
    if g.user["role"] == "faculty":
        person = db.one("SELECT * FROM faculty WHERE user_id = ?", g.user["id"])
        classes = db.rows("SELECT * FROM timetable WHERE faculty = ? COLLATE NOCASE AND day = ? ORDER BY period",
                          person["name"], today)
        return render_template("home_faculty.html", f=person, today=today, classes=classes,
                               times={p["number"]: p for p in periods},
                               total=db.one("SELECT COUNT(*) n FROM students")["n"],
                               sheets=recent_sheets(updated_by=person["name"]), inbox=inbox(5),
                               college=college_attendance(), taken=taken_on(date.today().isoformat()),
                               departments=db.departments(), counts=class_counts())
    totals = {
        "students": db.one("SELECT COUNT(*) n FROM students")["n"],
        "waiting": db.one("SELECT COUNT(*) n FROM students WHERE user_id IS NULL")["n"],
        "faculty": db.one("SELECT COUNT(*) n FROM faculty")["n"],
        "timetables": db.one("SELECT COUNT(*) n FROM (SELECT 1 FROM timetable GROUP BY department, year, section)")["n"],
    }
    return render_template("home_admin.html", totals=totals, departments=db.departments(), counts=class_counts(),
                           marks=college_summary(), sheets=recent_sheets(), limit=pass_percent(),
                           college=college_attendance(), taken=len(taken_on(date.today().isoformat())),
                           sent=sent(5), mail_ready=mailer.ready())


TABS = {"general": "General", "departments": "Departments", "marks": "Exams and marks",
        "attendance": "Attendance", "email": "Notifications and email", "periods": "Period timings",
        "admins": "Admins"}


@bp.get("/settings")
@security.admin_required
def settings():
    tab = request.args.get("tab")
    mail = mailer.config()
    mail["has_password"] = bool(mail.pop("password"))  # never sent back to the page
    return render_template("settings.html", tab=tab if tab in TABS else "general", tabs=TABS, mail=mail,
                           rules=rules(), mail_error=db.setting("mail_error"), mail_ready=mailer.ready(),
                           auto={k: db.setting(f"auto_{k}", "1") == "1" for k in ("attendance", "marks")},
                           exams="\n".join(configured_exams()), limit=pass_percent(), departments=db.departments(),
                           periods=db.rows("SELECT * FROM periods ORDER BY number"),
                           admins=db.rows("SELECT id, login_id FROM users WHERE role = 'admin' ORDER BY login_id"))


@bp.post("/settings/<action>")
@security.admin_required
def change(action):
    handler, tab = {
        "college": (_college, "general"), "department": (_add_department, "departments"),
        "department-delete": (_delete_department, "departments"), "marks": (_marks, "marks"),
        "attendance": (_attendance, "attendance"), "automatic": (_automatic, "email"), "email": (_email, "email"),
        "email-test": (_email_test, "email"), "periods": (_periods, "periods"), "admin": (_add_admin, "admins"),
        "admin-delete": (_delete_admin, "admins"),
    }.get(action, (None, None))
    if not handler:
        return redirect(url_for("admin.settings"))
    try:
        flash(handler(request.form), "ok")
        db.get_db().commit()
    except Invalid as error:
        db.get_db().rollback()
        flash(str(error), "error")
    return redirect(url_for("admin.settings", tab=tab))


def _college(form):
    name = clean_text(form.get("college_name"), 100)
    if not name:
        raise Invalid("Enter the college name.")
    db.get_db().execute("INSERT OR REPLACE INTO settings VALUES ('college_name', ?)", (name,))
    return "College name saved."


def _add_department(form):
    code = clean_text(form.get("code"), 20).upper()
    name = clean_text(form.get("name"), 80)
    if not code or not name:
        raise Invalid("Enter a short code and the full department name.")
    try:
        db.insert("departments", {"code": code, "name": name})
    except sqlite3.IntegrityError:
        raise Invalid(f"{code} is already in the list.")
    return f"{code} added."


def _delete_department(form):
    code = form.get("code", "")
    try:
        db.get_db().execute("DELETE FROM departments WHERE code = ?", (code,))
    except sqlite3.IntegrityError:
        raise Invalid(f"{code} still has students, faculty or a timetable. Move or delete those first.")
    return f"{code} removed."


def _marks(form):
    names = []
    for line in form.get("exams", "").splitlines():
        name = clean_text(line, 60)
        if squash(name) and squash(name) not in [squash(n) for n in names]:
            names.append(name)
    limit = form.get("pass_percent", type=float)
    if not names:
        raise Invalid("Enter at least one exam name.")
    if limit is None or not 0 <= limit <= 100:
        raise Invalid("Pass mark should be a percentage from 0 to 100.")
    for key, value in (("exams", "\n".join(names)), ("pass_percent", f"{limit:g}")):
        db.get_db().execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, value))
    return "Exam settings saved."


def _save(**values):
    for key, value in values.items():
        db.get_db().execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))


def _attendance(form):
    limit, after = form.get("limit", type=float), form.get("after", type=int)
    if limit is None or not 0 <= limit <= 100:
        raise Invalid("Minimum attendance should be a percentage from 0 to 100.")
    if after is None or not 1 <= after <= 500:
        raise Invalid("Classes held before alerts should be a whole number from 1 to 500.")
    since = form.get("since", "")
    if since:
        try:
            since = date.fromisoformat(since).isoformat()
        except ValueError:
            raise Invalid("Choose a valid start date.")
    _save(attendance_percent=f"{limit:g}", attendance_after=after, attendance_since=since)
    return "Attendance settings saved."


def _automatic(form):
    _save(auto_attendance=int("attendance" in form), auto_marks=int("marks" in form))
    return "Automatic notifications saved."


def _email(form):
    on = "on" in form
    host = clean_text(form.get("host"), 200)
    port = form.get("port", type=int)
    address = clean_email(form.get("from_address"))
    url = clean_text(form.get("portal_url"), 200).rstrip("/")
    if host and not re.fullmatch(r"[A-Za-z0-9.-]+", host):
        raise Invalid("Enter only the server name, such as smtp.gmail.com.")
    if port is None or not 1 <= port <= 65535:
        raise Invalid("Port should be a number, usually 587 or 465.")
    if on and not (host and address):
        raise Invalid("Enter the mail server and the sender's email address before turning email on.")
    if url and not re.fullmatch(r"https?://[^\s/]+(/[^\s]*)?", url):
        raise Invalid("The portal address should start with http:// or https://.")
    old = mailer.config()
    username, password = clean_text(form.get("username"), 200), form.get("password", "")
    if not password and username:
        # A saved password only ever goes to the server and account it was typed for.
        if old["password"] and (old["host"], old["username"]) != (host, username):
            raise Invalid("Type the password again, because the server or username changed.")
        password = old["password"]
    elif host.lower() == "smtp.gmail.com":
        password = re.sub(r"\s", "", password)  # Google shows it in four groups
        if not re.fullmatch(r"[A-Za-z]{16}", password):
            raise Invalid(f"A Gmail app password has exactly 16 letters, but you entered {len(password)} characters. "
                          "Create one at myaccount.google.com/apppasswords and paste only those letters. "
                          "Your normal Gmail password won't work.")
    _save(mail_on=int(on), mail_host=host, mail_port=port, mail_username=username,
          mail_security="ssl" if form.get("security") == "ssl" else "starttls", mail_from=address,
          mail_password=password if username else "", mail_from_name=" ".join(clean_text(form.get("from_name"), 100).split()),
          portal_url=url, mail_error="")
    mailer.wake()
    return "Email settings saved. Send a test email to check them." if on else "Email settings saved. Email is off."


def _email_test(form):
    address = clean_email(form.get("address"))
    if not address:
        raise Invalid("Enter an email address for the test.")
    if not mailer.ready():
        raise Invalid("Save the email settings with email turned on first.")
    try:
        mailer.send_test(address)
    except (OSError, ValueError) as error:
        raise Invalid(f"The test email was not sent. {mailer.explain(error)}")
    _save(mail_error="")
    return f"Test email sent to {address}. Check that it arrived, including the spam folder."


def _periods(form):
    previous = ""
    for row in db.rows("SELECT number FROM periods ORDER BY number"):
        number = row["number"]
        starts, ends = form.get(f"starts{number}", "")[:5], form.get(f"ends{number}", "")[:5]
        if bool(starts) != bool(ends):
            raise Invalid(f"Period {number} needs both a start and an end time.")
        if starts:
            if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in (starts, ends)):
                raise Invalid(f"Period {number} has a time that is not valid.")
            if ends <= starts or starts < previous:
                raise Invalid(f"Period {number} should start after the one before it and end after it starts.")
            previous = ends
        db.get_db().execute("UPDATE periods SET starts = ?, ends = ? WHERE number = ?", (starts, ends, number))
    return "Period timings saved."


def _add_admin(form):
    username = clean_text(form.get("username"), 60)
    if not username:
        raise Invalid("Enter a username.")
    hashed = security.check_new_password(form.get("password", ""), form.get("password2", ""))
    try:
        db.insert("users", {"role": "admin", "login_id": username, "password_hash": hashed, "must_change": 1})
    except sqlite3.IntegrityError:
        raise Invalid(f"There is already an admin called {username}.")
    return f"Admin {username} added. They will choose their own password when they first sign in."


def _delete_admin(form):
    admin_id = form.get("id", type=int)
    if admin_id == g.user["id"]:
        raise Invalid("You can't remove your own admin account.")
    db.get_db().execute("DELETE FROM users WHERE id = ? AND role = 'admin'", (admin_id,))
    return "Admin removed."
