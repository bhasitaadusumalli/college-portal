"""Faculty directory and profiles."""
import secrets
import sqlite3

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   send_from_directory, url_for)

from . import db, security, sheets
from .records import FACULTY_FIELDS, Invalid, clean_faculty, require_department

bp = Blueprint("faculty", __name__)
# Set by the admin only, not by the faculty member.
ADMIN_ONLY = ("emp_id", "department", "designation", "joined")


def _get(faculty_id):
    return db.one("SELECT * FROM faculty WHERE id = ?", faculty_id) or abort(404)


def _is_own(person):
    return g.user["role"] == "faculty" and person["user_id"] == g.user["id"]


def _photo_path(name):
    return current_app.config["DATA_DIR"] / "photos" / name


def _save_photo(upload):
    """Store an uploaded photo after checking what the file really contains."""
    if not upload or not upload.filename:
        return None
    data = upload.read()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = "webp"
    else:
        raise Invalid("The photo should be a JPG, PNG or WebP picture.")
    name = f"{secrets.token_hex(12)}.{ext}"
    _photo_path(name).write_bytes(data)
    return name


@bp.get("/faculty")
@security.role_required()
def index():
    department = request.args.get("department", "")
    q = request.args.get("q", "").strip()
    like = f"%{q}%"
    people = db.rows(
        "SELECT * FROM faculty WHERE (? = '' OR department = ?)"
        " AND (name LIKE ? OR emp_id LIKE ? OR subjects LIKE ?) ORDER BY department, name",
        department, department, like, like, like)
    return render_template("faculty.html", people=people, departments=db.departments(), department=department, q=q)


@bp.get("/faculty/<int:faculty_id>")
@security.role_required()
def detail(faculty_id):
    person = _get(faculty_id)
    classes = db.rows("SELECT * FROM timetable WHERE faculty = ? COLLATE NOCASE ORDER BY period", person["name"])
    return render_template("faculty_detail.html", f=person, classes=classes, own=_is_own(person))


@bp.get("/faculty/me")
@security.role_required("faculty")
def mine():
    person = db.one("SELECT id FROM faculty WHERE user_id = ?", g.user["id"]) or abort(404)
    return redirect(url_for("faculty.detail", faculty_id=person["id"]))


@bp.get("/faculty/<int:faculty_id>/photo")
@security.role_required()
def photo(faculty_id):
    person = _get(faculty_id)
    if not person["photo"]:
        abort(404)
    return send_from_directory(current_app.config["DATA_DIR"] / "photos", person["photo"])


@bp.route("/faculty/new", methods=["GET", "POST"])
@security.admin_required
def new():
    if request.method == "POST":
        saved = None
        try:
            values = clean_faculty(request.form)
            values["department"] = require_department(db.get_db(), values["department"])
            saved = _save_photo(request.files.get("photo"))
            values["photo"] = saved or ""
            person = _get(db.insert("faculty", values))
            password = security.set_temporary_password("faculty", person)
            db.get_db().commit()
            return render_template("credentials.html", back=url_for("faculty.detail", faculty_id=person["id"]),
                                   id_label="Employee ID", people=[(person["emp_id"], person["name"], password)])
        except sqlite3.IntegrityError:
            db.get_db().rollback()
            if saved:
                _photo_path(saved).unlink(missing_ok=True)
            flash("A faculty member with this employee ID already exists.", "error")
        except Invalid as error:
            flash(str(error), "error")
        return render_template("faculty_form.html", data=request.form, f=None, departments=db.departments()), 400
    return render_template("faculty_form.html", data=request.args, f=None, departments=db.departments())


@bp.route("/faculty/<int:faculty_id>/edit", methods=["GET", "POST"])
@security.staff_required
def edit(faculty_id):
    person = _get(faculty_id)
    if g.user["role"] != "admin" and not _is_own(person):
        abort(403)
    if request.method == "POST":
        try:
            locked = ("emp_id",) if g.user["role"] == "admin" else ADMIN_ONLY
            raw = {k: v for k, v in request.form.items() if k not in locked}
            required = ("name", "department") if g.user["role"] == "admin" else ("name",)
            values = clean_faculty(raw, required=required)
            if "department" in values:
                values["department"] = require_department(db.get_db(), values["department"])
            photo_name = _save_photo(request.files.get("photo"))
            if photo_name:
                values["photo"] = photo_name
            db.update("faculty", faculty_id, values)
            if values["name"] != person["name"]:
                # Timetables show faculty by name, so a corrected name carries over.
                db.get_db().execute("UPDATE timetable SET faculty = ? WHERE faculty = ? COLLATE NOCASE",
                                    (values["name"], person["name"]))
            db.get_db().commit()
            if photo_name and person["photo"]:
                _photo_path(person["photo"]).unlink(missing_ok=True)
            flash("Changes saved.", "ok")
            return redirect(url_for("faculty.detail", faculty_id=faculty_id))
        except Invalid as error:
            flash(str(error), "error")
            return render_template("faculty_form.html", data={**dict(person), **request.form.to_dict()}, f=person,
                                   departments=db.departments()), 400
    return render_template("faculty_form.html", data=person, f=person, departments=db.departments())


@bp.post("/faculty/<int:faculty_id>/delete")
@security.admin_required
def delete(faculty_id):
    person = _get(faculty_id)
    conn = db.get_db()
    conn.execute("DELETE FROM faculty WHERE id = ?", (faculty_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (person["user_id"],))
    conn.commit()
    if person["photo"]:
        _photo_path(person["photo"]).unlink(missing_ok=True)
    flash(f"{person['name']} was deleted.", "ok")
    return redirect(url_for("faculty.index"))


@bp.post("/faculty/<int:faculty_id>/reset")
@security.admin_required
def reset(faculty_id):
    person = _get(faculty_id)
    password = security.set_temporary_password("faculty", person)
    db.get_db().commit()
    return render_template("credentials.html", back=url_for("faculty.detail", faculty_id=faculty_id),
                           id_label="Employee ID", people=[(person["emp_id"], person["name"], password)])


@bp.route("/faculty/import", methods=["GET", "POST"])
@security.admin_required
def import_file():
    context = {
        "what": "faculty", "fields": FACULTY_FIELDS, "required": ("emp_id", "name", "department"),
        "template_url": url_for("faculty.template"), "back": url_for("faculty.index"),
    }
    if request.method == "POST":
        try:
            records = sheets.to_records(sheets.read_rows(request.files.get("file")), FACULTY_FIELDS, ("emp_id",))
            conn = db.get_db()
            result = sheets.import_people(conn, records, "faculty", "emp_id", clean_faculty)
            people = []
            for faculty_id in result["new_ids"]:
                person = _get(faculty_id)
                people.append((person["emp_id"], person["name"], security.set_temporary_password("faculty", person)))
            conn.commit()
            return render_template("import.html", result=result, people=people, id_label="Employee ID", **context)
        except Invalid as error:
            flash(str(error), "error")
            return render_template("import.html", **context), 400
    return render_template("import.html", **context)


@bp.get("/faculty/template")
@security.admin_required
def template():
    example = ["FAC001", "Dr. Meena Rao", "CSE", "Professor", "Ph.D", "Databases", "DBMS, Data Structures", "12",
               "meena@example.com", "9000000003", "01-07-2014", ""]
    return sheets.send_table("faculty-template", [f[0] for f in FACULTY_FIELDS.values()], [example],
                             request.args.get("format", "xlsx"))


@bp.get("/faculty/export")
@security.admin_required
def export():
    people = db.rows("SELECT * FROM faculty ORDER BY department, name")
    return sheets.send_table("faculty", [f[0] for f in FACULTY_FIELDS.values()],
                             [[p[k] for k in FACULTY_FIELDS] for p in people], request.args.get("format", "xlsx"))
