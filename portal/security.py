"""Sign-in state, role checks, CSRF protection and attempt limiting."""
import hmac
import secrets
import threading
import time
from functools import wraps

from flask import abort, g, redirect, request, session, url_for
from werkzeug.security import generate_password_hash

from . import db
from .records import Invalid

MIN_PASSWORD = 8
_MAX_FAILURES = 5
_WINDOW = 5 * 60
_failures = {}
_lock = threading.Lock()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def role_required(*roles):
    """Allow only the given roles. With no roles, any signed-in user may enter."""
    def wrap(view):
        @wraps(view)
        def inner(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return inner
    return wrap


staff_required = role_required("faculty", "admin")
admin_required = role_required("admin")


def check_new_password(password, again):
    if len(password) < MIN_PASSWORD:
        raise Invalid(f"Use a password with at least {MIN_PASSWORD} characters.")
    if password != again:
        raise Invalid("The two passwords don't match.")
    return generate_password_hash(password)


def blocked(key):
    """True when this key has failed too often in the last few minutes."""
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failures.get(key, []) if now - t < _WINDOW]
        if recent:
            _failures[key] = recent
        else:
            _failures.pop(key, None)
        return len(recent) >= _MAX_FAILURES


def record_failure(key):
    with _lock:
        _failures.setdefault(key, []).append(time.monotonic())


def clear_failures(key):
    with _lock:
        _failures.pop(key, None)


def sign_in(user):
    session.clear()
    session["uid"] = user["id"]
    session["pv"] = user["password_version"]


def set_temporary_password(table, person):
    """Give a student or faculty member a one-time password and return it.

    `table` is 'students' or 'faculty'. Creates the account when there is none.
    """
    role, id_column = {"students": ("student", "reg_no"), "faculty": ("faculty", "emp_id")}[table]
    password = secrets.token_urlsafe(9)
    hashed = generate_password_hash(password)
    if person["user_id"]:
        db.get_db().execute(
            "UPDATE users SET password_hash = ?, must_change = 1,"
            " password_version = password_version + 1 WHERE id = ?",
            (hashed, person["user_id"]),
        )
    else:
        user_id = db.insert("users", {
            "role": role, "login_id": person[id_column], "password_hash": hashed, "must_change": 1,
        })
        db.update(table, person["id"], {"user_id": user_id})
    return password


def init_app(app):
    @app.before_request
    def guard():
        g.user = None
        if request.endpoint == "static":
            return None
        if "uid" in session:
            user = db.one("SELECT * FROM users WHERE id = ?", session["uid"])
            if user and user["password_version"] == session.get("pv"):
                g.user = user
            else:
                session.clear()
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            if not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()) or not sent:
                abort(400)
        if g.user and g.user["must_change"] and request.endpoint not in ("auth.password", "auth.logout"):
            return redirect(url_for("auth.password"))
        return None

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'self'"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response
