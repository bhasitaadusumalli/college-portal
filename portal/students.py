"""Student records: lookup, year and department lists, add, edit, import, export."""
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, security, sheets
from .attendance import student_attendance
from .marks import overall_marks, pass_percent, student_report
from .records import STUDENT_FIELDS, YEARS, Invalid, clean_student, require_department

bp = Blueprint("students", __name__)
PAGE = 50
CONTACT_FIELDS = ("email", "phone", "guardian_name", "guardian_phone", "address")


def _get(student_id):
    return db.one("SELECT * FROM students WHERE id = ?", student_id) or abort(404)


def _filters():
    """Turn the list filters in the address bar into a WHERE clause."""
    where, args = ["1 = 1"], []
    department = request.args.get("department", "")
    year = request.args.get("year", type=int)
    section = request.args.get("section", "").strip()
    q = request.args.get("q", "").strip()
    if department:
        where.append("department = ?")
        args.append(department)
    if year:
        where.append("year = ?")
        args.append(year)
    if section:
        where.append("section = ?")
        args.append(section.upper())
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(reg_no LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\')")
        args += [like, like]
    active = {"department": department, "year": year or "", "section": section, "q": q}
    return " AND ".join(where), args, active


@bp.get("/students")
@security.staff_required
def index():
    where, args, active = _filters()
    if active["q"]:
        exact = db.one("SELECT id FROM students WHERE reg_no = ?", active["q"].replace(" ", ""))
        if exact:
            return redirect(url_for("students.detail", student_id=exact["id"]))
    page = max(request.args.get("page", 1, type=int), 1)
    total = db.one(f"SELECT COUNT(*) n FROM students WHERE {where}", *args)["n"]
    found = db.rows(
        f"SELECT * FROM students WHERE {where} ORDER BY department, year, section, reg_no LIMIT ? OFFSET ?",
        *args, PAGE, (page - 1) * PAGE)
    return render_template(
        "students.html", students=found, total=total, page=page, pages=max((total + PAGE - 1) // PAGE, 1),
        active=active, params={k: v for k, v in active.items() if v},
        departments=db.departments(), counts=class_counts())


def class_counts():
    return {(r["department"], r["year"]): r["n"] for r in db.rows(
        "SELECT department, year, COUNT(*) n FROM students GROUP BY department, year")}


@bp.get("/students/<int:student_id>")
@security.staff_required
def detail(student_id):
    return render_template("student_detail.html", s=_get(student_id), report=student_report(student_id),
                           overall=overall_marks(student_id), att=student_attendance(student_id), limit=pass_percent())


@bp.route("/students/new", methods=["GET", "POST"])
@security.staff_required
def new():
    if request.method == "POST":
        try:
            values = clean_student(request.form)
            values["department"] = require_department(db.get_db(), values["department"])
            student_id = db.insert("students", values)
            db.get_db().commit()
            flash(f"{values['name']} was added.", "ok")
            return redirect(url_for("students.detail", student_id=student_id))
        except sqlite3.IntegrityError:
            flash("A student with this register number already exists.", "error")
        except Invalid as error:
            flash(str(error), "error")
        return render_template("student_form.html", data=request.form, s=None, departments=db.departments()), 400
    return render_template("student_form.html", data=request.args, s=None, departments=db.departments())


@bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@security.staff_required
def edit(student_id):
    student = _get(student_id)
    if request.method == "POST":
        try:
            raw = {k: v for k, v in request.form.items() if k != "reg_no"}
            values = clean_student(raw, required=("name", "department", "year"))
            values["department"] = require_department(db.get_db(), values["department"])
            db.update("students", student_id, values)
            db.get_db().commit()
            flash("Changes saved.", "ok")
            return redirect(url_for("students.detail", student_id=student_id))
        except Invalid as error:
            flash(str(error), "error")
            return render_template("student_form.html", data=request.form, s=student,
                                   departments=db.departments()), 400
    return render_template("student_form.html", data=student, s=student, departments=db.departments())


@bp.post("/students/<int:student_id>/delete")
@security.admin_required
def delete(student_id):
    student = _get(student_id)
    conn = db.get_db()
    conn.execute("DELETE FROM students WHERE id = ?", (student_id,))
    conn.execute("DELETE FROM users WHERE id = ?", (student["user_id"],))
    conn.commit()
    flash(f"{student['name']} was deleted.", "ok")
    return redirect(url_for("students.index"))


@bp.post("/students/<int:student_id>/reset")
@security.admin_required
def reset(student_id):
    student = _get(student_id)
    password = security.set_temporary_password("students", student)
    db.get_db().commit()
    return render_template("credentials.html", back=url_for("students.detail", student_id=student_id),
                           id_label="Register number", people=[(student["reg_no"], student["name"], password)])


@bp.route("/my-details", methods=["GET", "POST"])
@security.role_required("student")
def mine():
    """A student's own record. They may change only their contact details."""
    student = db.one("SELECT * FROM students WHERE user_id = ?", g.user["id"]) or abort(404)
    if request.method == "POST":
        try:
            raw = {k: request.form.get(k, "") for k in CONTACT_FIELDS}
            db.update("students", student["id"], clean_student(raw, required=("email", "phone")))
            db.get_db().commit()
            flash("Your contact details were saved.", "ok")
            return redirect(url_for("students.mine"))
        except Invalid as error:
            flash(str(error), "error")
            return render_template("my_details.html", s=student, data=request.form), 400
    return render_template("my_details.html", s=student, data=student)


@bp.route("/students/import", methods=["GET", "POST"])
@security.staff_required
def import_file():
    context = {
        "what": "students", "fields": STUDENT_FIELDS, "required": ("reg_no", "name", "department", "year"),
        "template_url": url_for("students.template"), "back": url_for("students.index"),
    }
    if request.method == "POST":
        try:
            records = sheets.to_records(sheets.read_rows(request.files.get("file")), STUDENT_FIELDS, ("reg_no",))
            conn = db.get_db()
            result = sheets.import_people(conn, records, "students", "reg_no", clean_student)
            conn.commit()
            return render_template("import.html", result=result, **context)
        except Invalid as error:
            flash(str(error), "error")
            return render_template("import.html", **context), 400
    return render_template("import.html", **context)


@bp.get("/students/template")
@security.staff_required
def template():
    example = ["25CSE001", "Asha Kumar", "CSE", "1", "A", "Female", "25-08-2007", "asha@example.com",
               "9000000001", "Ravi Kumar", "9000000002", "12 Example Street"]
    return sheets.send_table("students-template", [f[0] for f in STUDENT_FIELDS.values()], [example],
                             request.args.get("format", "xlsx"))


@bp.get("/students/export")
@security.staff_required
def export():
    where, args, active = _filters()
    found = db.rows(f"SELECT * FROM students WHERE {where} ORDER BY department, year, section, reg_no", *args)
    year = active["year"] if active["year"] in YEARS else ""
    name = "-".join(str(p) for p in ("students", active["department"], f"year{year}" if year else "") if p)
    return sheets.send_table(name, [f[0] for f in STUDENT_FIELDS.values()],
                             [[s[k] for k in STUDENT_FIELDS] for s in found], request.args.get("format", "xlsx"))
