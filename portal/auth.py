"""Sign in, student sign up, first-time setup and passwords."""
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import db, security
from .records import Invalid, clean_student, clean_text, require_department

bp = Blueprint("auth", __name__)

ROLES = {
    "student": ("Student", "Register number"),
    "faculty": ("Faculty", "Employee ID"),
    "admin": ("Admin", "Username"),
}
_DUMMY_HASH = generate_password_hash("not a real password")


def _has_admin():
    return db.one("SELECT 1 FROM users WHERE role = 'admin'") is not None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("admin.dashboard"))
    if not _has_admin():
        return redirect(url_for("auth.setup"))
    role = request.values.get("role", "student")
    if role not in ROLES:
        abort(404)
    if request.method == "POST":
        login_id = request.form.get("login_id", "").strip()
        key = ("login", role, login_id.lower(), request.remote_addr)
        if security.blocked(key):
            flash("Too many wrong attempts. Wait 5 minutes and try again.", "error")
            return render_template("login.html", role=role, roles=ROLES, login_id=login_id), 429
        user = db.one("SELECT * FROM users WHERE role = ? AND login_id = ?", role, login_id)
        # Always check a hash so the response time doesn't reveal which accounts exist.
        matches = check_password_hash(user["password_hash"] if user else _DUMMY_HASH,
                                      request.form.get("password", ""))
        if user and matches:
            security.clear_failures(key)
            security.sign_in(user)
            return redirect(url_for("admin.dashboard"))
        security.record_failure(key)
        flash(f"That {ROLES[role][1].lower()} and password don't match a {ROLES[role][0].lower()} account.", "error")
        return render_template("login.html", role=role, roles=ROLES, login_id=login_id), 401
    return render_template("login.html", role=role, roles=ROLES, login_id="")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("admin.dashboard"))
    if request.method == "POST":
        try:
            _register_student(request.form)
            flash("Your account is ready. Sign in with your register number and password.", "ok")
            return redirect(url_for("auth.login", role="student"))
        except Invalid as error:
            flash(str(error), "error")
            return render_template("register.html", data=request.form, departments=db.departments()), 400
    return render_template("register.html", data={}, departments=db.departments())


def _register_student(form):
    conn = db.get_db()
    values = clean_student(form, required=("reg_no", "name", "department", "year", "email", "phone", "dob"))
    values["department"] = require_department(conn, values["department"])
    hashed = security.check_new_password(form.get("password", ""), form.get("password2", ""))

    existing = db.one("SELECT * FROM students WHERE reg_no = ?", values["reg_no"])
    if existing and existing["user_id"]:
        raise Invalid("This register number already has an account. Sign in, or ask the admin to reset the password.")
    if existing:
        # The college already added this student. Only the real student should be able
        # to take over the record, so the email and date of birth must both match it.
        key = ("claim", values["reg_no"], request.remote_addr)
        if security.blocked(key):
            raise Invalid("Too many attempts for this register number. Wait 5 minutes and try again.")
        on_record = (existing["email"], existing["dob"])
        if not all(on_record) or on_record != (values["email"], values["dob"]):
            security.record_failure(key)
            raise Invalid("This register number is already on the college records, but the email and date of birth "
                          "don't match them. Ask the college office to correct your record or give you a password.")
    try:
        user_id = db.insert("users", {"role": "student", "login_id": values["reg_no"], "password_hash": hashed})
        if existing:
            # Keep the college's own details and only fill the gaps.
            gaps = {k: v for k, v in values.items() if v and not existing[k]}
            db.update("students", existing["id"], {**gaps, "user_id": user_id})
        else:
            db.insert("students", {**values, "user_id": user_id})
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise Invalid("This register number already has an account.")


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """Create the first admin. Works once, and only from the computer running the portal."""
    if _has_admin():
        return redirect(url_for("auth.login"))
    if request.remote_addr not in ("127.0.0.1", "::1"):
        abort(403)
    if request.method == "POST":
        try:
            username = clean_text(request.form.get("username"), 60)
            college = clean_text(request.form.get("college_name"), 100)
            if not username or not college:
                raise Invalid("Enter the college name and a username.")
            hashed = security.check_new_password(request.form.get("password", ""), request.form.get("password2", ""))
            db.insert("users", {"role": "admin", "login_id": username, "password_hash": hashed})
            db.get_db().execute("INSERT OR REPLACE INTO settings VALUES ('college_name', ?)", (college,))
            db.get_db().commit()
            flash("Admin account created. Sign in to continue.", "ok")
            return redirect(url_for("auth.login", role="admin"))
        except Invalid as error:
            flash(str(error), "error")
    return render_template("setup.html", data=request.form)


@bp.route("/password", methods=["GET", "POST"])
@security.role_required()
def password():
    if request.method == "POST":
        key = ("password", g.user["id"])
        try:
            if security.blocked(key):
                raise Invalid("Too many wrong attempts. Wait 5 minutes and try again.")
            if not check_password_hash(g.user["password_hash"], request.form.get("current", "")):
                security.record_failure(key)
                raise Invalid("Your current password is not correct.")
            new = request.form.get("password", "")
            if new == request.form.get("current"):
                raise Invalid("Choose a password different from the current one.")
            hashed = security.check_new_password(new, request.form.get("password2", ""))
            db.get_db().execute(
                "UPDATE users SET password_hash = ?, must_change = 0, password_version = password_version + 1"
                " WHERE id = ?", (hashed, g.user["id"]))
            db.get_db().commit()
            security.sign_in(db.one("SELECT * FROM users WHERE id = ?", g.user["id"]))
            flash("Password changed.", "ok")
            return redirect(url_for("admin.dashboard"))
        except Invalid as error:
            flash(str(error), "error")
    return render_template("password.html")
