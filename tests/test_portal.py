"""Run with: python -m pytest tests"""
import io
import re
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portal import create_app, security  # noqa: E402

PW = "first-pass-123"
STUDENT = {"reg_no": "25cse001", "name": "Asha Kumar", "department": "CSE", "year": "1", "section": "a",
           "dob": "2007-08-25", "email": "asha@example.com", "phone": "9000000001", "password": PW, "password2": PW}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class Browser:
    def __init__(self, app):
        self.c = app.test_client()

    def get(self, url, **kw):
        return self.c.get(url, follow_redirects=True, **kw)

    def post(self, url, data=None, **kw):
        self.c.get("/login")
        self.c.get("/password")
        with self.c.session_transaction() as s:
            token = s.setdefault("csrf", "t")
        return self.c.post(url, data={**(data or {}), "csrf": token}, follow_redirects=True, **kw)

    def login(self, role, login_id, password=PW):
        return self.post("/login", {"role": role, "login_id": login_id, "password": password})

    def upload(self, url, name, content, **data):
        return self.post(url, {**data, "file": (io.BytesIO(content), name)}, content_type="multipart/form-data")


@pytest.fixture
def app(tmp_path):
    security._failures.clear()
    app = create_app(tmp_path)
    Browser(app).post("/setup", {"college_name": "Test College", "username": "head", "password": PW, "password2": PW})
    return app


@pytest.fixture
def admin(app):
    b = Browser(app)
    assert b"Students by department" in b.login("admin", "head").data
    return b


@pytest.fixture
def teacher(app, admin):
    page = admin.post("/faculty/new", {"emp_id": "F1", "name": "Dr. Meena Rao", "department": "CSE",
                                       "designation": "Professor", "phone": "9000000003"})
    temp = re.search(r'<td class="num">([^<]+)</td>', page.text)[1]
    b = Browser(app)
    assert "Choose your own password" in b.login("faculty", "F1", temp).text
    assert "Choose your own password" in b.get("/students").text
    b.post("/password", {"current": temp, "password": PW, "password2": PW})
    return b


@pytest.fixture
def student(app):
    b = Browser(app)
    assert "Your account is ready" in b.post("/register", STUDENT).text
    assert "Asha Kumar" in b.login("student", "25CSE001").text
    return b


def xlsx(rows, merge=None):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    if merge:
        book.active.merge_cells(merge)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_login_needs_matching_role(app, student):
    b = Browser(app)
    assert b.login("faculty", "25CSE001").status_code == 401
    assert b.login("admin", "25CSE001").status_code == 401
    assert b.c.get("/students").headers["Location"] == "/login"


def test_setup_works_once(app):
    b = Browser(app)
    b.post("/setup", {"college_name": "X", "username": "evil", "password": PW, "password2": PW})
    assert b.login("admin", "evil").status_code == 401


def test_repeated_wrong_passwords_are_blocked(app):
    b = Browser(app)
    for _ in range(5):
        assert b.login("admin", "head", "wrong").status_code == 401
    assert b.login("admin", "head").status_code == 429


def test_posts_need_csrf_token(admin):
    assert admin.c.post("/settings/college", data={"college_name": "Hacked"}).status_code == 400


def test_student_limits(student, teacher):
    for url in ("/students", "/students/1", "/students/import", "/students/export", "/settings", "/faculty/new",
                "/faculty/export", "/timetable/import", "/faculty/1/edit"):
        assert student.get(url).status_code == 403, url
    for url in ("/timetable/cell", "/timetable/clear", "/students/1/delete", "/settings/college"):
        assert student.post(url).status_code == 403, url
    assert "9000000003" not in student.get("/faculty/1").text
    assert "9000000003" in teacher.get("/faculty/1").text


def test_faculty_limits(teacher, student, admin):
    admin.post("/faculty/new", {"emp_id": "F2", "name": "Other", "department": "IT"})
    assert teacher.get("/settings").status_code == 403
    assert teacher.get("/faculty/2/edit").status_code == 403
    assert teacher.post("/students/1/delete").status_code == 403
    page = teacher.post("/faculty/1/edit", {"name": "Dr. Meena R", "designation": "Principal", "department": "IT",
                                            "subjects": "DBMS", "photo": (io.BytesIO(PNG), "me.png")},
                        content_type="multipart/form-data").text
    assert "Dr. Meena R" in page and "DBMS" in page and "Principal" not in page
    assert teacher.get("/faculty/1/photo").data == PNG
    bad = teacher.post("/faculty/1/edit", {"name": "X", "photo": (io.BytesIO(b"<script>"), "me.png")},
                       content_type="multipart/form-data")
    assert bad.status_code == 400


def test_student_edits_contact_only(student):
    page = student.post("/my-details", {"email": "new@example.com", "phone": "9111111111", "year": "4", "name": "Z"})
    assert "new@example.com" in page.text and "1st year" in page.text and "Asha Kumar" in page.text


def test_lookup_by_register_number(teacher, student):
    page = teacher.get("/students?q=25cse001").text
    assert "asha@example.com" in page and "2007-08-25" in page
    assert "No students match" in teacher.get("/students?q=nobody").text
    assert "Asha Kumar" in teacher.get("/students?department=CSE&year=1").text
    assert "Asha Kumar" not in teacher.get("/students?department=CSE&year=2").text


def test_claiming_an_imported_record(app, admin):
    csv = "Register number,Name,Department,Year,DOB,Email\n25CSE001,Asha K,IT,2,25-08-2007,asha@example.com\n" \
          "25CSE002,Ravi,IT,2,,\n"
    admin.upload("/students/import", "s.csv", csv.encode())
    b = Browser(app)
    assert "match them" in b.post("/register", {**STUDENT, "dob": "2007-08-26"}).text
    assert "match them" in b.post("/register", {**STUDENT, "reg_no": "25CSE002"}).text
    assert "Your account is ready" in b.post("/register", STUDENT).text
    home = b.login("student", "25CSE001").text
    assert "Asha K<" in home and "IT 2nd year" in home and "9000000001" in home
    assert "already has an account" in Browser(app).post("/register", STUDENT).text


def test_student_csv_import(teacher):
    csv = ("Student list 2025\nS.No,Roll No,Student Name,Branch,Year,Sec,Mobile No,DOB\n"
           "1,A1,Anu,Computer Science & Engineering,II Year,b,90000 00011,5/3/2006\n"
           "2,A2,Bala,AI and Data Science,3,,,\n3,A3,,CSE,1,,,\n4,2.1E+11,Cee,CSE,1,,,\n5,A5,Dee,CSE,9,,,\n")
    page = teacher.upload("/students/import", "list.csv", csv.encode("cp1252")).text
    assert "2 added, 0 updated, 3 not saved" in page
    assert "shortened by Excel" in page and "Name is required" in page and "New departments added: ADS" in page
    anu = teacher.get("/students?q=A1").text
    assert "2006-03-05" in anu and "9000000011" in anu and "CSE 2nd year, section B" in anu
    again = teacher.upload("/students/import", "list.csv", b"reg no,phone,name\nA1,9222222222,\n").text
    assert "0 added, 1 updated" in again
    anu = teacher.get("/students?q=A1").text
    assert "9222222222" in anu and "Anu" in anu


def test_student_excel_import_and_export(teacher):
    from datetime import datetime
    data = xlsx([["Register Number", "Name", "Dept", "Year", "Phone", "Date of Birth"],
                 [210001, "'=1+1", "ECE", 1, 9000000012, datetime(2006, 3, 5)]])
    assert "1 added" in teacher.upload("/students/import", "s.xlsx", data).text
    page = teacher.get("/students?q=210001").text
    assert "9000000012" in page and "2006-03-05" in page
    out = teacher.get("/students/export?format=xlsx").data
    sheet = load_workbook(io.BytesIO(out)).active
    assert sheet["A2"].value == "210001"
    assert sheet["B2"].value == "'=1+1"  # exported as text, never as a live formula
    assert "1 updated" in teacher.upload("/students/import", "back.xlsx", out).text


@pytest.mark.parametrize("name,content", [("a.xlsx", b"junk"), ("a.xls", b"x"), ("a.pdf", b"x"), ("a.csv", b""),
                                          ("a.csv", b"foo,bar\n1,2\n"), ("a.csv", b"reg no,name\n")])
def test_bad_files_are_explained(teacher, name, content):
    response = teacher.upload("/students/import", name, content)
    assert response.status_code == 400 and 'class="note error"' in response.text


def test_faculty_import_gives_passwords(app, admin):
    csv = b"Emp ID,Faculty Name,Dept\nF7,Kiran,ECE\nF8,Lata,EEE\n"
    page = admin.upload("/faculty/import", "f.csv", csv).text
    temp = dict(re.findall(r'<td>(F\d)</td><td>\w+</td><td class="num">([^<]+)</td>', page))
    assert set(temp) == {"F7", "F8"}
    assert "Choose your own password" in Browser(app).login("faculty", "F7", temp["F7"]).text


CELL = {"department": "CSE", "year": "1", "section": "A", "day": "Monday", "period": "1",
        "subject": "DBMS", "faculty": "Dr. Meena Rao", "room": "101"}


def test_timetable_edit_and_view(teacher, student, admin):
    assert "Monday period 1 saved" in teacher.post("/timetable/cell", CELL).text
    page = student.get("/timetable?department=ECE&year=3").text
    assert "DBMS" in page and "Import file" not in page
    assert "also has CSE" in admin.post("/timetable/cell", {**CELL, "year": "2"}).text
    assert "DBMS" in teacher.get("/faculty/1").text
    admin.post("/timetable/cell", {**CELL, "subject": "", "faculty": "", "room": ""})
    assert "been added yet" in student.get("/timetable").text


@pytest.mark.parametrize("fmt", ["xlsx", "csv"])
def test_timetable_download_imports_back(teacher, student, fmt):
    teacher.post("/timetable/cell", CELL)
    teacher.post("/timetable/cell", {**CELL, "day": "Friday", "period": "3", "faculty": ""})
    data = student.get(f"/timetable/download?format={fmt}").data
    page = teacher.upload("/timetable/import", f"t.{fmt}", data, department="ECE", year="2", section="B").text
    assert "2 periods saved" in page
    grid = teacher.get("/timetable?department=ECE&year=2&section=B").text
    assert grid.count("<b>DBMS</b>") == 2 and grid.count("<small>101</small>") == 2


def test_timetable_list_import(teacher):
    csv = b"Department,Year,Section,Day,Period,Subject\nCSE,2,A,Mon,1,Maths\nECE,III,B,tuesday,P2,Signals\nCSE,2,A,Sun,1,X\n"
    page = teacher.upload("/timetable/import", "t.csv", csv, department="IT", year="1").text
    assert "2 periods saved, 1 row not saved" in page
    assert "Signals" in teacher.get("/timetable?department=ECE&year=3&section=B").text


def test_timetable_grid_by_time_with_merged_lab(teacher):
    data = xlsx([["Class", "CSE", "Year", 3, "Sem", 1], ["Day/Time", "9:00-9:50", "9:50-10:40", "Break", "10:55-11:45"],
                 ["MON", "Maths", "Lab", None, None], ["TUE", "Lab", None, "x", "Physics"]], merge="B4:C4")
    page = teacher.upload("/timetable/import", "t.xlsx", data, department="CSE", year="3", section="A").text
    assert "5 periods saved" in page


def test_settings(admin, student):
    assert "still has students" in admin.post("/settings/department-delete", {"code": "CSE"}).text
    assert "CIVIL removed" in admin.post("/settings/department-delete", {"code": "CIVIL"}).text
    assert "AIML added" in admin.post("/settings/department", {"code": "aiml", "name": "AI and ML"}).text
    assert "remove your own" in admin.post("/settings/admin-delete", {"id": "1"}).text


def test_reset_signs_out_old_session(admin, student):
    page = admin.post("/students/1/reset").text
    assert "Temporary passwords" in page
    assert "Sign in as student" in student.get("/").text


def test_delete_student(app, admin, student):
    assert "was deleted" in admin.post("/students/1/delete").text
    assert Browser(app).login("student", "25CSE001").status_code == 401


def test_every_page_renders(admin, teacher, student):
    for url in ("/", "/students", "/students/new", "/students/1", "/students/1/edit", "/students/import",
                "/students/template", "/students/export", "/faculty", "/faculty/new", "/faculty/1", "/faculty/1/edit",
                "/faculty/import", "/faculty/template", "/faculty/export", "/timetable", "/timetable/import",
                "/timetable/download", "/settings", "/password"):
        assert admin.get(url).status_code == 200, url
    for url in ("/", "/faculty/me", "/faculty/1/edit", "/timetable"):
        assert teacher.get(url).status_code == 200, url
    for url in ("/", "/my-details", "/faculty", "/faculty/1", "/timetable/download", "/password"):
        assert student.get(url).status_code == 200, url
    assert student.get("/nothing").status_code == 404


def test_one_copy_per_data_folder(tmp_path):
    from portal import single
    first = single.claim(tmp_path)
    assert first and single.claim(tmp_path) is None
    first.close()
    again = single.claim(tmp_path)
    assert again
    again.close()
    single.save_port(tmp_path, 5055)
    assert single.running_port(tmp_path) == 5055
