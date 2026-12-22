"""Attendance, notifications and email. Run with: python -m pytest tests"""
import smtplib
from datetime import date, timedelta

import pytest
from test_marks import SHEET, pair  # noqa: F401
from test_portal import admin, app, student, teacher  # noqa: F401

from portal import mailer

CLASS = {"department": "CSE", "year": "1", "section": "A"}
QUERY = "department=CSE&year=1&section=A"
MAIL = {"on": "1", "host": "smtp.example.com", "port": "587", "security": "starttls", "username": "u@example.com",
        "password": "app-pass-xyz", "from_address": "college@example.com", "from_name": "Test College"}


def take(who, marks, period=1, days_ago=0, subject="DBMS"):
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    return who.post("/attendance/take", {**CLASS, "period": period, "date": day, "subject": subject,
                                         **{f"a{i}": v for i, v in marks.items()}})


class FakeServer:
    """Stands in for the mail server and remembers what was sent."""
    def __init__(self, fail=None):
        self.out, self.fail = [], fail or {}

    def send_message(self, message, sender, to):
        if to[0] in self.fail:
            raise self.fail[to[0]]
        self.out.append((to[0], message))

    def close(self):
        pass


@pytest.fixture
def post(admin, monkeypatch):  # noqa: F811
    server = FakeServer()
    monkeypatch.setattr(mailer, "_connect", lambda cfg: server)
    assert "Email settings saved" in admin.post("/settings/email", MAIL).text
    return server


def deliver(app):  # noqa: F811
    with app.app_context():
        return mailer.send_queued()


def test_attendance_is_calculated(teacher, student, pair):  # noqa: F811
    page = teacher.get(f"/attendance/take?{QUERY}&period=1").text
    assert "Asha Kumar" in page and "Bala" in page
    assert "1 present, 1 absent" in take(teacher, {1: "P", 2: "A"}).text
    take(teacher, {1: "A", 2: "A"}, period=2)
    take(teacher, {1: "P", 2: "P"}, period=3, subject="Maths")
    page = teacher.get(f"/attendance?{QUERY}").text
    assert "66.7%" in page and "33.3%" in page and "1 of 2" in page and "Dr. Meena Rao" in page
    mine = student.get("/my-attendance").text
    assert "66.7%" in mine and "period 2: DBMS" in mine and "Bala" not in mine
    assert "2 of 3 classes" in student.get("/").text and "66.7%" in teacher.get("/students/1").text
    assert b"33.3" in teacher.get(f"/attendance/download?{QUERY}&format=csv").data


def test_sheet_can_be_changed_and_removed(teacher, pair):  # noqa: F811
    take(teacher, {1: "A", 2: "A"})
    take(teacher, {1: "P", 2: "A"})
    assert "1 of 2 present" in teacher.get(f"/attendance?{QUERY}").text
    teacher.post("/attendance/clear", {**CLASS, "period": 1, "date": date.today().isoformat()})
    assert "Percentages appear here" in teacher.get(f"/attendance?{QUERY}").text


def test_bad_attendance_is_refused(teacher, student, pair):  # noqa: F811
    assert "future date" in take(teacher, {1: "P"}, days_ago=-1).text
    assert take(teacher, {1: "P"}, period=99).status_code == 400
    assert take(teacher, {1: "P"}, subject=" ").status_code == 400
    assert take(teacher, {99: "P", 1: "X"}).status_code == 400
    assert "Percentages appear here" in teacher.get(f"/attendance?{QUERY}").text
    for url in ("/attendance", "/attendance/take?period=1", "/attendance/download", "/notifications/new"):
        assert student.get(url).status_code == 403, url
    assert take(student, {1: "P"}).status_code == 403
    assert teacher.get("/my-attendance").status_code == 403


def test_low_attendance_alert_goes_once_to_that_student(app, admin, teacher, student, pair, post):  # noqa: F811
    admin.post("/settings/attendance", {"limit": "75", "after": "4", "since": ""})
    for n in range(3):
        assert "alert sent" not in take(teacher, {1: "A", 2: "P"}, days_ago=n).text
    assert "alert sent to 1 student." in take(teacher, {1: "P", 2: "P"}, days_ago=3).text
    assert "alert sent" not in take(teacher, {1: "A", 2: "P"}, days_ago=4).text  # already told
    home = student.get("/").text
    assert "Low attendance." in home and "Notifications (1 new)" in home
    text = student.get("/notifications").text
    assert "attended 1 of 4 classes" in text and "Attend the next 8 classes" in text
    assert "(1 new)" not in student.get("/").text
    assert deliver(app) == (1, True)
    assert [to for to, _ in post.out] == ["asha@example.com"]
    assert "25%" in post.out[0][1].get_content()
    for n in range(5, 40):  # back above the minimum, then down again: a second alert
        take(teacher, {1: "P", 2: "P"}, days_ago=n)
    sent = [take(teacher, {1: "A", 2: "P"}, period=2, days_ago=n).text for n in range(12)]
    assert sum("alert sent to 1 student" in page for page in sent) == 1


def test_count_from_date_and_manual_alert(admin, teacher, student, pair):  # noqa: F811
    admin.post("/settings/attendance", {"limit": "75", "after": "1", "since": ""})
    admin.post("/settings/automatic", {})
    assert "alert sent" not in take(teacher, {1: "A", 2: "P"}, days_ago=5).text
    assert "alert sent to 1 student" in teacher.post("/attendance/alert", {**CLASS, "student": ["1", "2"]}).text
    admin.post("/settings/attendance", {"limit": "75", "after": "1", "since": date.today().isoformat()})
    assert "Percentages appear here" in teacher.get(f"/attendance?{QUERY}").text
    assert "0 to 100" in admin.post("/settings/attendance", {"limit": "101", "after": "1"}).text


def test_messages_reach_only_chosen_people(app, admin, teacher, student, pair, post):  # noqa: F811
    message = {"title": "Fees\r\nBcc: x@example.com", "body": "Pay by Friday", "email": "1"}
    page = teacher.post("/notifications/new", {**message, "to": "pick", "student": "1"}).text
    assert "Sent to 1 person" in page
    assert "Pay by Friday" in student.get("/notifications").text
    teacher.post("/notifications/new", {**message, "to": "class", **CLASS, "student": "2", "body": "Only Bala"})
    assert "Only Bala" not in student.get("/notifications").text
    assert "at least one person" in teacher.post("/notifications/new", {**message, "to": "pick", "student": "99"}).text
    listed = teacher.get("/notifications/new?to=pick&reg=25CSE001").text
    assert "asha@example.com" in listed and 'value="1" checked' in listed and 'value="2" checked' not in listed
    assert "at least one person" in teacher.post("/notifications/new", {**message, "to": "class", **CLASS}).text
    for to in ("students", "faculty", "everyone"):
        assert teacher.post("/notifications/new", {**message, "to": to}).status_code == 403
    assert "Sent to 3 people" in admin.post("/notifications/new", {**message, "to": "everyone", "body": "Holiday"}).text
    assert "Holiday" in teacher.get("/").text and "Holiday" in student.get("/").text
    deliver(app)
    assert [to for to, _ in post.out] == ["asha@example.com", "asha@example.com"]  # the others have no address
    assert post.out[0][1]["Bcc"] is None and post.out[0][1]["Subject"] == "Fees Bcc: x@example.com"
    assert "No email address" in admin.get("/notifications/sent/3").text
    assert teacher.get("/notifications/sent/3").status_code == 403
    assert student.get("/notifications/sent/1").status_code == 403


def test_online_host_sends_email_after_the_page(app, admin, student, post):  # noqa: F811
    app.config["SEND_AFTER_PAGE"] = True  # as on PythonAnywhere, which has no background threads
    page = admin.post("/notifications/new", {"title": "Exam", "body": "Monday 9am", "email": "1", "to": "everyone"})
    page.close()  # the server does this once the page has reached the browser
    assert [to for to, _ in post.out] == ["asha@example.com"]
    admin.get("/").close()
    assert len(post.out) == 1  # nothing waiting, nothing sent again


def test_hosted_entry_point(tmp_path, monkeypatch):
    monkeypatch.setenv("PORTAL_DATA", str(tmp_path))
    monkeypatch.setenv("HTTPS", "1")
    monkeypatch.setenv("PORTAL_HOSTED", "1")
    import importlib
    import hosted
    hosted = importlib.reload(hosted)
    assert hosted.application.config["SEND_AFTER_PAGE"] and hosted.application.config["SESSION_COOKIE_SECURE"]
    seen = {}
    wrapped = hosted._real_address(lambda environ, start: seen.setdefault("ip", environ["REMOTE_ADDR"]))
    wrapped({"REMOTE_ADDR": "10.0.0.1", "HTTP_X_REAL_IP": " 203.0.113.9 "}, None)
    assert seen["ip"] == "203.0.113.9"


def test_marks_notify_and_add_up(teacher, student, pair):  # noqa: F811
    teacher.post("/marks/enter", {**SHEET, "m1": "20", "m2": "10"})
    teacher.post("/marks/enter", {**SHEET, "m1": "20", "m2": "11"})  # unchanged for student 1
    teacher.post("/marks/enter", {**SHEET, "exam": "Mid 2", "m1": "25"})
    text = student.get("/notifications").text
    assert text.count("<b>Mid 1 marks</b>") == 1 and "Mid 2 marks" in text
    mine = student.get("/my-marks").text
    assert "All exams together" in mine and "45 of 60" in mine and "75%" in mine


def test_email_failures(app, admin, student, post, monkeypatch):  # noqa: F811
    def write(body):
        admin.post("/notifications/new", {"title": "T", "body": body, "email": "1", "to": "students"})
    post.fail["asha@example.com"] = smtplib.SMTPRecipientsRefused({"asha@example.com": (550, b"No such user")})
    write("one")
    assert deliver(app) == (1, True)
    assert "No such user" in admin.get("/notifications/sent/1").text
    post.fail.clear()
    admin.post("/notifications/sent/1/retry")
    deliver(app)
    assert len(post.out) == 1

    def refuse(cfg):
        raise smtplib.SMTPAuthenticationError(535, b"bad")
    monkeypatch.setattr(mailer, "_connect", refuse)
    write("two")
    assert deliver(app) == (0, False)
    assert "rejected the username or password" in admin.get("/notifications").text
    assert "test email was not sent" in admin.post("/settings/email-test", {"address": "a@example.com"}).text
    monkeypatch.setattr(mailer, "_connect", lambda cfg: post)
    assert deliver(app) == (1, True) and len(post.out) == 2
    assert "Email is not going out" not in admin.get("/notifications").text


def test_email_password_stays_private(app, admin, teacher, post):  # noqa: F811
    page = admin.get("/settings?tab=email").text
    assert "app-pass-xyz" not in page and "need to enter it again" in page and "<details>" in page
    kept = {**MAIL, "password": ""}
    assert "Email settings saved" in admin.post("/settings/email", kept).text
    assert "Type the password again" in admin.post("/settings/email", {**kept, "host": "other.example.com"}).text
    with app.app_context():
        assert mailer.config()["password"] == "app-pass-xyz" and mailer.config()["host"] == "smtp.example.com"
    assert teacher.post("/settings/email", MAIL).status_code == 403


def test_without_email_set_up_nothing_is_queued(app, admin, student):  # noqa: F811
    admin.post("/notifications/new", {"title": "T", "body": "Hello", "email": "1", "to": "students"})
    assert "Hello" in student.get("/notifications").text
    assert "Not sent by email" in admin.get("/notifications/sent/1").text


def test_deleting_a_student_removes_attendance(admin, teacher, student):  # noqa: F811
    take(teacher, {1: "P"})
    admin.post("/notifications/new", {"title": "T", "body": "Hello", "to": "students"})
    assert "was deleted" in admin.post("/students/1/delete").text
    for url in ("/", "/attendance", "/notifications", "/notifications/sent/1"):
        assert admin.get(url).status_code == 200, url
    for to in ("class", "pick", "students", "faculty", "everyone"):
        assert admin.get(f"/notifications/new?to={to}").status_code == 200
    for tab in ("attendance", "email"):
        assert "Save" in admin.get(f"/settings?tab={tab}").text


def test_wrong_gmail_password_is_explained(app, admin, monkeypatch):  # noqa: F811
    gmail = {**MAIL, "host": "smtp.gmail.com"}
    page = admin.post("/settings/email", {**gmail, "password": "a" * 24}).text
    assert "exactly 16 letters, but you entered 24" in page
    assert "Email settings saved" in admin.post("/settings/email", {**gmail, "password": "abcd efgh ijkl mnop"}).text
    with app.app_context():
        assert mailer.config()["password"] == "abcdefghijklmnop"

    class HangsUp:
        def __init__(self, *args, **kwargs):
            pass

        def starttls(self, context):
            pass

        def login(self, username, password):
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")

        def close(self):
            pass
    monkeypatch.setattr(smtplib, "SMTP", HangsUp)
    page = admin.post("/settings/email-test", {"address": "a@example.com"}).text
    assert "rejected the username or password" in page
