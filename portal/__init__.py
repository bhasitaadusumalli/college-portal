"""Application factory."""
import os
import secrets
from datetime import date
from pathlib import Path

from flask import Flask, g, render_template

from . import admin, attendance, auth, db, faculty, mailer, marks, notifications, security, students, timetable
from .records import SECTION_DEFAULT, YEARS, year_label


def _secret_key(folder: Path) -> str:
    """Create the cookie-signing key once and reuse it on later starts."""
    path = folder / "secret.key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


def create_app(data_dir=None):
    app = Flask(__name__)
    root = Path(__file__).resolve().parent.parent
    folder = Path(data_dir or os.environ.get("PORTAL_DATA") or root / "data")
    (folder / "photos").mkdir(parents=True, exist_ok=True)

    app.config.update(
        DATA_DIR=folder,
        DATABASE=str(folder / "college.db"),
        SECRET_KEY=_secret_key(folder),
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Set HTTPS=1 once the portal is served over https.
        SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1",
        # Online hosts such as PythonAnywhere don't allow background threads (see hosted.py).
        SEND_AFTER_PAGE=os.environ.get("PORTAL_HOSTED") == "1",
    )

    db.init_app(app)
    security.init_app(app)
    mailer.send_after(app)
    for module in (auth, students, faculty, timetable, marks, attendance, notifications, admin):
        app.register_blueprint(module.bp)

    @app.context_processor
    def shared():
        return {
            "user": g.get("user"),
            "college_name": db.setting("college_name", "College Portal"),
            "YEARS": YEARS,
            "SECTION_DEFAULT": SECTION_DEFAULT,
            "csrf_token": security.csrf_token,
            "unread_count": notifications.unread_count,
        }

    app.jinja_env.filters["year_label"] = year_label
    app.jinja_env.filters["number"] = marks.number
    app.jinja_env.filters["day"] = lambda text: date.fromisoformat(str(text)[:10]).strftime("%d %b %Y")
    app.jinja_env.filters["initials"] = lambda name: "".join(
        part[0] for part in (name or "?").replace(".", " ").split()[:2]
    ).upper()

    messages = {
        400: ("That request could not be accepted", "Go back, reload the page and try again."),
        403: ("You don't have access to this page", "This page is for a different role."),
        404: ("Page not found", "The record may have been removed, or the link is wrong."),
        413: ("That file is too large", "Files can be up to 5 MB."),
        500: ("Something went wrong", "Nothing was saved. Try again in a moment."),
    }
    for code, (title, text) in messages.items():
        app.register_error_handler(
            code,
            lambda _e, c=code, t=title, m=text: (render_template("error.html", title=t, message=m), c),
        )
    return app
