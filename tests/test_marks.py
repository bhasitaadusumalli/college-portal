"""Marks, results and settings. Run with: python -m pytest tests"""
import io

import pytest
from openpyxl import load_workbook
from test_portal import PW, STUDENT, Browser, admin, app, student, teacher, xlsx  # noqa: F401

SHEET = {"department": "CSE", "year": "1", "section": "A", "semester": "1", "exam": "Mid 1", "subject": "DBMS",
         "max_marks": "30"}
CLASS = "department=CSE&year=1&section=A&semester=1&exam=Mid+1"


@pytest.fixture
def pair(admin, student):  # noqa: F811
    """Two students in CSE first year: ids 1 (with an account) and 2."""
    admin.post("/students/new", {"reg_no": "25CSE002", "name": "Bala", "department": "CSE", "year": "1"})


def test_enter_marks_and_student_sees_them(teacher, student, pair):  # noqa: F811
    page = teacher.get(f"/marks/enter?{CLASS}&subject=DBMS").text
    assert "Asha Kumar" in page and "Bala" in page
    saved = teacher.post("/marks/enter", {**SHEET, "m1": "24.5", "m2": "ab"}).text
    assert "DBMS marks saved for 2 students" in saved and "AB" in saved and "81.7%" in saved
    mine = student.get("/my-marks").text
    assert "24.5" in mine and "Bala" not in mine and "Passed all" in mine
    assert "24.5 of 30" in student.get("/").text
    assert "24.5" in teacher.get("/students/1").text
    assert "DBMS, Mid 1" in teacher.get("/").text


def test_bad_marks_save_nothing(teacher, pair):  # noqa: F811
    bad = teacher.post("/marks/enter", {**SHEET, "m1": "20", "m2": "31"})
    assert bad.status_code == 400 and "more than the maximum" in bad.text and 'value="20"' in bad.text
    assert "No marks for this exam yet" in teacher.get(f"/marks?{CLASS}").text
    for text in ("-1", "abc", "nan", "1e2"):
        assert teacher.post("/marks/enter", {**SHEET, "m1": text}).status_code == 400
    assert teacher.post("/marks/enter", {**SHEET, "max_marks": "0", "m1": "0"}).status_code == 400


def test_clearing_a_mark_removes_it(teacher, pair):  # noqa: F811
    teacher.post("/marks/enter", {**SHEET, "m1": "20", "m2": "10"})
    teacher.post("/marks/enter", {**SHEET, "subject": "dbms", "m1": "21", "m2": ""})
    page = teacher.get(f"/marks?{CLASS}").text
    assert "1 of 2" in page and page.count("Not entered") == 1 and ">dbms<" not in page


def test_marks_for_other_classes_are_ignored(admin, pair):  # noqa: F811
    admin.post("/students/new", {"reg_no": "25IT001", "name": "Other", "department": "IT", "year": "1"})
    admin.post("/marks/enter", {**SHEET, "m3": "20"})
    assert "No marks have been entered" in admin.get("/students/3").text


def test_students_cannot_reach_staff_marks(student):  # noqa: F811
    for url in ("/marks", "/marks/enter", "/marks/import", "/marks/download"):
        assert student.get(url).status_code == 403, url
    assert student.post("/marks/enter", {**SHEET, "m1": "30"}).status_code == 403


def test_staff_have_no_my_marks(teacher):  # noqa: F811
    assert teacher.get("/my-marks").status_code == 403


@pytest.mark.parametrize("fmt", ["xlsx", "csv"])
def test_download_imports_back(teacher, pair, fmt):  # noqa: F811
    teacher.post("/marks/enter", {**SHEET, "m1": "24.5", "m2": "ab"})
    teacher.post("/marks/enter", {**SHEET, "subject": "Maths", "max_marks": "50", "m1": "12"})
    data = teacher.get(f"/marks/download?{CLASS}&format={fmt}").data
    if fmt == "xlsx":
        rows = list(load_workbook(io.BytesIO(data)).active.iter_rows(values_only=True))
        assert rows[1] == ("Register number", "Name", "DBMS (30)", "Maths (50)", "Total", "Percentage", "Result")
        assert rows[2][2:] == ("24.5", "12", "36.5", "45.6", "Fail")
    page = teacher.upload("/marks/import", f"m.{fmt}", data, department="CSE", year="1", semester="2", exam="Mid 2",
                          max_marks="100").text
    assert "3 marks saved" in page
    copy = teacher.get("/marks?department=CSE&year=1&section=A&semester=2&exam=Mid+2").text
    assert "out of 30" in copy and "out of 50" in copy and "24.5" in copy and "AB" in copy


def test_import_class_sheet_with_errors(teacher, pair):  # noqa: F811
    data = xlsx([["Mid exam"], ["S.No", "Roll No", "Student Name", "DBMS", "Physics (20)", "Total"],
                 [1, "25cse001", "Asha", 45, 25, 70], [2, "25CSE002", "Bala", "AB", 11, 11], [3, "NOBODY", "X", 1, 1, 2]])
    page = teacher.upload("/marks/import", "m.xlsx", data, department="CSE", year="1", semester="1", exam="Mid 1",
                          max_marks="50").text
    assert "3 marks saved, 2 not saved" in page
    assert "Physics: 25 is more than the maximum of 20" in page and "NOBODY is not in the student list" in page


def test_import_list(teacher, pair):  # noqa: F811
    csv = b"Reg No,Subject,Marks,Max Marks,Exam,Sem\n25CSE001,C,60,75,semester exam,Sem 1\n25CSE002,C,20,,,\n25CSE002,C,x,,,\n"
    page = teacher.upload("/marks/import", "m.csv", csv, department="CSE", year="1", semester="1", exam="Mid 1",
                          max_marks="25").text
    assert "2 marks saved, 1 not saved" in page
    assert "Semester exam" in teacher.get("/students/1").text


def test_settings_tabs_and_pass_mark(admin, teacher, pair):  # noqa: F811
    for tab, text in (("general", "College name"), ("departments", "Short code"), ("marks", "Pass mark"),
                      ("periods", "Period timings"), ("admins", "First password"), ("junk", "College name")):
        assert text in admin.get(f"/settings?tab={tab}").text
    teacher.post("/marks/enter", {**SHEET, "m1": "15"})
    assert "Passed all" in teacher.get("/students/1").text
    page = admin.post("/settings/marks", {"exams": "Unit test\r\n\r\nunit test\r\nFinal", "pass_percent": "60"}).text
    assert "Exam settings saved" in page
    assert "1 below pass mark" in teacher.get("/students/1").text
    options = teacher.get("/marks").text
    assert options.count(">Unit test<") == 1 and ">Mid 1<" in options  # still used, so still offered
    assert "percentage from 0 to 100" in admin.post("/settings/marks", {"exams": "A", "pass_percent": "140"}).text


def test_deleting_a_student_removes_marks(admin, student):  # noqa: F811
    admin.post("/marks/enter", {**SHEET, "m1": "15"})
    assert "50%" in admin.get("/").text
    assert "was deleted" in admin.post("/students/1/delete").text
    assert "None yet" in admin.get("/").text


def test_pages_render_when_empty(admin, student):  # noqa: F811
    for url in ("/", "/marks", "/marks/enter", "/marks/enter?subject=X", "/marks/import", "/marks/download"):
        assert admin.get(url).status_code == 200, url
    assert "once your faculty enter them" in student.get("/my-marks").text
