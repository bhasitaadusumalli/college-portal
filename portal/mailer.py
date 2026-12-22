"""Email sending. Messages wait in the database and a background thread sends them.

Hosts that don't allow background threads (PythonAnywhere) set SEND_AFTER_PAGE instead:
waiting email then goes out straight after the page that queued it has been sent.
"""
import smtplib
import socket
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from flask import current_app, g, has_request_context

from . import db

BATCH = 100
MAX_TRIES = 5
_wake = threading.Event()


def config():
    return {
        "on": db.setting("mail_on") == "1", "host": db.setting("mail_host"),
        "port": int(db.setting("mail_port", "587")), "security": db.setting("mail_security", "starttls"),
        "username": db.setting("mail_username"), "password": db.setting("mail_password"),
        "from_name": db.setting("mail_from_name") or db.setting("college_name", "College Portal"),
        "from_address": db.setting("mail_from"), "portal_url": db.setting("portal_url"),
    }


def ready():
    cfg = config()
    return bool(cfg["on"] and cfg["host"] and cfg["from_address"])


def wake():
    """Look for waiting email now: in the background, or after this page on a host without one."""
    if has_request_context() and current_app.config.get("SEND_AFTER_PAGE"):
        g.mail_waiting = True
    _wake.set()


def send_now(app):
    """Send everything waiting, a batch at a time. Used where background threads aren't allowed."""
    try:
        with app.app_context():
            for _ in range(5):
                handled, worked = send_queued()
                if not worked or handled < BATCH:
                    break
    except Exception:
        app.logger.exception("Sending email failed")


def send_after(app):
    """Hook send_now onto each page that queued email, so the person doesn't wait for it."""
    @app.after_request
    def later(response):
        if g.pop("mail_waiting", False):
            response.call_on_close(lambda: send_now(app))
        return response


def explain(error):
    """Turn a mail error into something an admin can act on."""
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return "The email service rejected the username or password. Gmail needs an app password, not the normal one."
    if isinstance(error, smtplib.SMTPServerDisconnected):
        return "The email server closed the connection. Check the port and the security choice, then try again."
    if isinstance(error, ssl.SSLError):
        return "A secure connection could not be made. Check the port and the security choice."
    if isinstance(error, (socket.gaierror, TimeoutError, ConnectionError)):
        return "The email server could not be reached. Check the server name, the port and the internet connection."
    if isinstance(error, smtplib.SMTPResponseException):
        detail = error.smtp_error
        detail = detail.decode("utf-8", "replace") if isinstance(detail, bytes) else str(detail)
        return f"The email service answered: {error.smtp_code} {detail}"[:300]
    return (str(error) or type(error).__name__)[:300]


def _connect(cfg):
    context = ssl.create_default_context()
    if cfg["security"] == "ssl":
        server = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=20, context=context)
    else:
        server = smtplib.SMTP(cfg["host"], cfg["port"], timeout=20)
    try:
        if cfg["security"] != "ssl":
            server.starttls(context=context)
        if cfg["username"]:
            try:
                server.login(cfg["username"], cfg["password"])
            except smtplib.SMTPServerDisconnected:
                # Gmail hangs up after a wrong password instead of saying so.
                raise smtplib.SMTPAuthenticationError(535, b"Connection closed during sign-in") from None
    except Exception:
        server.close()
        raise
    return server


def _build(cfg, address, name, title, text, link=""):
    message = EmailMessage()
    message["Subject"] = " ".join(title.split())
    message["From"] = formataddr((cfg["from_name"], cfg["from_address"]))
    message["To"] = address
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=cfg["from_address"].rpartition("@")[2])
    if cfg["portal_url"]:
        where = f"Open the college portal: {cfg['portal_url']}{link}"
    else:
        where = "Sign in to the college portal to see more."
    message.set_content(f"Dear {name},\n\n{text}\n\n{where}\n\n{db.setting('college_name', 'College Portal')}\n")
    return message


def send_test(address):
    """Send one email straight away, so the admin sees any problem at once."""
    cfg = config()
    server = _connect(cfg)
    try:
        server.send_message(_build(cfg, address, "admin", "Test email from the college portal",
                                   "Email from the college portal is working."), cfg["from_address"], [address])
    finally:
        server.close()


def _note_error(text):
    db.get_db().execute("INSERT OR REPLACE INTO settings VALUES ('mail_error', ?)", (text,))
    db.get_db().commit()


def send_queued():
    """Send one batch. Returns (number handled, whether the email service worked)."""
    cfg = config()
    if not ready():
        return 0, True
    waiting = db.rows(
        "SELECT r.id, r.email, r.detail, r.tries, m.title, m.body, m.link, COALESCE(s.name, f.name) name"
        " FROM recipients r JOIN messages m ON m.id = r.message_id LEFT JOIN students s ON s.id = r.student_id"
        " LEFT JOIN faculty f ON f.id = r.faculty_id WHERE r.email_status = 'queued' ORDER BY r.tries, r.id LIMIT ?",
        BATCH)
    if not waiting:
        return 0, True
    try:
        server = _connect(cfg)
    except (OSError, ValueError) as error:  # every smtplib error is an OSError
        _note_error(explain(error))
        return 0, False

    def finish(row, status, error="", tries=None):
        db.get_db().execute("UPDATE recipients SET email_status = ?, email_error = ?, tries = ? WHERE id = ?",
                            (status, error, row["tries"] if tries is None else tries, row["id"]))
        db.get_db().commit()

    handled = 0
    try:
        for row in waiting:
            try:
                message = _build(cfg, row["email"], row["name"], row["title"], row["detail"] or row["body"], row["link"])
                server.send_message(message, cfg["from_address"], [row["email"]])
                finish(row, "sent")
            except smtplib.SMTPRecipientsRefused as error:
                code, reason = next(iter(error.recipients.values()), (550, b"refused"))
                reason = reason.decode("utf-8", "replace") if isinstance(reason, bytes) else str(reason)
                again = code < 500 and row["tries"] + 1 < MAX_TRIES
                finish(row, "queued" if again else "failed", f"{code} {reason}"[:300], row["tries"] + 1)
            except (ValueError, IndexError, smtplib.SMTPNotSupportedError):
                finish(row, "failed", "This email address can't be used.")
            except OSError as error:
                # The service itself had a problem, so stop here and try the rest later.
                tries = row["tries"] + 1
                finish(row, "queued" if tries < MAX_TRIES else "failed", explain(error), tries)
                _note_error(explain(error))
                return handled, False
            handled += 1
    finally:
        server.close()
    _note_error("")
    return handled, True


def start(app):
    """Run the sender in the background for as long as the portal runs."""
    def loop():
        delay = 5
        while True:
            _wake.wait(delay)
            _wake.clear()
            try:
                with app.app_context():
                    handled, worked = send_queued()
                delay = 600 if not worked else 1 if handled == BATCH else 60
            except Exception:
                app.logger.exception("Sending email failed")
                delay = 600
    threading.Thread(target=loop, name="mailer", daemon=True).start()
