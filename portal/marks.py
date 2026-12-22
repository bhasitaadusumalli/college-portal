"""Student marks: entry sheets, class results, import, download and summaries."""
import re
from datetime import datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, mailer, notifications, security, sheets
from .records import STUDENT_FIELDS, Invalid, clean_id, clean_text, squash, year_label
from .timetable import chosen_class, editor_name, own_student

bp = Blueprint("marks", __name__)
SEMESTERS = range(1, 9)
DEFAULT_EXAMS = "Mid 1\nMid 2\nSemester exam"
ABSENT = ("ab", "a", "abs", "absent")

LIST_FIELDS = {
    "reg_no": STUDENT_FIELDS["reg_no"],
    "subject": ("Subject", ["subject", "subjectname", "course", "paper"]),
    "marks": ("Marks", ["marks", "mark", "score", "marksobtained", "obtainedmarks", "marksscored"]),
    "max_marks": ("Maximum marks", ["maximummarks", "maxmarks", "max", "outof", "totalmarks"]),
    "exam": ("Exam", ["exam", "examname", "examination", "test", "examtype"]),
    "semester": ("Semester", ["semester", "sem"]),
}
# Columns of a one-row-per-student sheet that are not subjects.
NOT_SUBJECTS = {"sno", "slno", "serialno", "name", "studentname", "department", "dept", "branch", "year", "section",
                "sec", "semester", "sem", "exam", "total", "percentage", "percent", "average", "result", "grade",
                "rank", "remarks"}


# ---- settings and small helpers ----

def pass_percent():
    return float(db.setting("pass_percent", "40"))


def configured_exams():
    return db.setting("exams", DEFAULT_EXAMS).split("\n")


def exam_names():
    """Exams from Settings, then any others that already have marks."""
    names = configured_exams()
    known = {squash(n) for n in names}
    used = [r["exam"] for r in db.rows("SELECT DISTINCT exam FROM marks ORDER BY exam")]
    return names + [n for n in used if squash(n) not in known]


def current_semester(year):
    """Odd semesters run July to December, even ones January to June."""
    return year * 2 - (1 if datetime.now().month >= 7 else 0)


def percent(score, maximum):
    return round(100 * score / maximum, 1) if maximum else 0


def number(value):
    return f"{value:g}"


def clean_exam(value):
    name = clean_text(value, 60).replace("\n", " ")
    if not name:
        raise Invalid("Choose an exam.")
    return next((n for n in exam_names() if squash(n) == squash(name)), name)


def clean_semester(value):
    match = re.fullmatch(r"(?:semester|sem)?\s*([1-8])", str(value or "").strip().lower())
    if not match:
        raise Invalid("Semester should be 1 to 8.")
    return int(match[1])


def clean_maximum(value):
    try:
        maximum = float(str(value).strip())
    except ValueError:
        maximum = 0
    if not 0 < maximum <= 1000:
        raise Invalid("Maximum marks should be a number from 1 to 1000.")
    return maximum


def clean_score(value, maximum):
    """Return a number, or None for absent."""
    text = str(value).strip()
    if text.lower() in ABSENT:
        return None
    if not re.fullmatch(r"\d{1,4}(\.\d+)?", text):
        raise Invalid(f"'{text[:20]}' is not a mark. Enter a number, or AB for absent.")
    score = round(float(text), 2)
    if score > maximum:
        raise Invalid(f"{number(score)} is more than the maximum of {number(maximum)}.")
    return score


def clean_subject(value):
    """Reuse the spelling already in use, so 'dbms' and 'DBMS' stay one subject."""
    name = clean_text(value, 100).replace("\n", " ")
    if not name:
        raise Invalid("Enter a subject.")
    known = db.one("SELECT subject FROM marks WHERE subject = ? COLLATE NOCASE"
                   " UNION ALL SELECT subject FROM timetable WHERE subject = ? COLLATE NOCASE LIMIT 1", name, name)
    return known["subject"] if known else name


def store(student_id, semester, exam, subject, score, maximum):
    """Save one mark. Returns True when it is new or different from before."""
    old = db.one("SELECT score, max_marks FROM marks WHERE student_id = ? AND semester = ? AND exam = ?"
                 " AND subject = ?", student_id, semester, exam, subject)
    db.get_db().execute(
        "INSERT OR REPLACE INTO marks (student_id, semester, exam, subject, score, max_marks, updated_by, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (student_id, semester, exam, subject, score, maximum, editor_name(), db.now()))
    return old is None or tuple(old) != (score, maximum)


def announce(changed):
    """Tell students about new marks. `changed` maps (student id, semester, exam) to a set of subjects."""
    if db.setting("auto_marks", "1") != "1" or not changed:
        return
    groups = {}
    for (student_id, semester, exam), subjects in changed.items():
        groups.setdefault((semester, exam, tuple(sorted(subjects, key=str.lower))), set()).add(student_id)
    students = db.rows("SELECT id, email FROM students")
    for (semester, exam, subjects), ids in groups.items():
        notifications.send(f"{exam} marks", f"Your {', '.join(subjects)} marks for {exam}, semester {semester}, "
                           "were added or changed. Open My marks to see them.",
                           [s for s in students if s["id"] in ids], link="/my-marks", automatic=True)


# ---- summaries used by the dashboards and student pages ----

def student_report(student_id):
    """A student's marks grouped by semester and exam, latest semester first."""
    limit = pass_percent()
    order = {name: i for i, name in enumerate(exam_names())}
    groups = {}
    for row in db.rows("SELECT * FROM marks WHERE student_id = ? ORDER BY subject", student_id):
        groups.setdefault((row["semester"], row["exam"]), []).append(row)
    report = []
    for (semester, exam), entries in sorted(groups.items(), key=lambda kv: (-kv[0][0], order.get(kv[0][1], 99))):
        subjects = [{
            "subject": e["subject"], "score": e["score"], "max": e["max_marks"],
            "percent": percent(e["score"] or 0, e["max_marks"]),
            "passed": e["score"] is not None and percent(e["score"], e["max_marks"]) >= limit,
        } for e in entries]
        total, maximum = sum(e["score"] or 0 for e in entries), sum(e["max_marks"] for e in entries)
        report.append({"semester": semester, "exam": exam, "subjects": subjects, "total": total, "max": maximum,
                       "percent": percent(total, maximum), "failed": sum(not s["passed"] for s in subjects)})
    return report


def overall_marks(student_id):
    """Marks added up across every exam: for each subject, each semester and everything together."""
    semesters = {}
    for r in db.rows("SELECT semester, subject, COUNT(*) exams, SUM(COALESCE(score, 0)) total, SUM(max_marks) max"
                     " FROM marks WHERE student_id = ? GROUP BY semester, subject ORDER BY semester DESC, subject",
                     student_id):
        semesters.setdefault(r["semester"], []).append({**dict(r), "percent": percent(r["total"], r["max"])})

    def add_up(subjects):
        total, maximum = sum(s["total"] for s in subjects), sum(s["max"] for s in subjects)
        return {"total": total, "max": maximum, "percent": percent(total, maximum)}
    return {"semesters": [{"semester": n, "subjects": s, **add_up(s)} for n, s in semesters.items()],
            **add_up([s for subjects in semesters.values() for s in subjects])}


def college_summary():
    """Average percentage overall and by department, and the share of subject results passed."""
    limit = pass_percent()
    overall = db.one("SELECT COUNT(*) n, SUM(COALESCE(score, 0)) got, SUM(max_marks) most,"
                     " SUM(score IS NOT NULL AND ROUND(100.0 * score / max_marks, 1) >= ?) passed FROM marks", limit)
    by_department = db.rows(
        "SELECT s.department, 100.0 * SUM(COALESCE(m.score, 0)) / SUM(m.max_marks) average FROM marks m"
        " JOIN students s ON s.id = m.student_id GROUP BY s.department ORDER BY s.department")
    return {
        "count": overall["n"],
        "average": percent(overall["got"] or 0, overall["most"]),
        "passed": percent(overall["passed"] or 0, overall["n"]),
        "departments": [(r["department"], round(r["average"], 1)) for r in by_department],
    }


def recent_sheets(limit=6, updated_by=None):
    """The mark sheets changed most recently."""
    return db.rows(
        "SELECT s.department, s.year, s.section, m.semester, m.exam, m.subject, COUNT(*) n,"
        " MAX(m.updated_at) updated_at, m.updated_by FROM marks m JOIN students s ON s.id = m.student_id"
        " WHERE ? IS NULL OR m.updated_by = ?"
        " GROUP BY s.department, s.year, s.section, m.semester, m.exam, m.subject"
        " ORDER BY MAX(m.updated_at) DESC LIMIT ?", updated_by, updated_by, limit)


# ---- class selection ----

def selection():
    """The class, semester and exam chosen at the top of the marks pages."""
    chosen = chosen_class()
    if not chosen:
        return None
    semester = request.values.get("semester", type=int)
    if semester not in SEMESTERS or semester > chosen[1] * 2:
        semester = current_semester(chosen[1])
    exam = request.values.get("exam") or configured_exams()[0]
    return {"department": chosen[0], "year": chosen[1], "section": chosen[2], "semester": semester,
            "exam": clean_exam(exam)}


def class_students(sel):
    return db.rows("SELECT id, reg_no, name FROM students WHERE department = ? AND year = ? AND section = ?"
                   " ORDER BY reg_no", sel["department"], sel["year"], sel["section"])


def class_subjects(sel):
    """Subjects from this class's timetable, offered as suggestions."""
    return [r["subject"] for r in db.rows(
        "SELECT DISTINCT subject FROM timetable WHERE department = ? AND year = ? AND section = ? ORDER BY subject",
        sel["department"], sel["year"], sel["section"])]


def class_results(sel):
    """Everything needed for the results table of one class and exam."""
    limit = pass_percent()
    students = class_students(sel)
    entries = db.rows(
        "SELECT m.* FROM marks m JOIN students s ON s.id = m.student_id WHERE s.department = ? AND s.year = ?"
        " AND s.section = ? AND m.semester = ? AND m.exam = ?", *sel.values())
    subjects = sorted({e["subject"] for e in entries}, key=str.lower)
    cells = {(e["student_id"], e["subject"]): e for e in entries}
    maximums = {s: {e["max_marks"] for e in entries if e["subject"] == s} for s in subjects}
    people = []
    for student in students:
        mine = [cells.get((student["id"], s)) for s in subjects]
        have = [e for e in mine if e]
        total, maximum = sum(e["score"] or 0 for e in have), sum(e["max_marks"] for e in have)
        failed = sum(e["score"] is None or percent(e["score"], e["max_marks"]) < limit for e in have)
        people.append({"student": student, "cells": mine, "total": total, "max": maximum,
                       "percent": percent(total, maximum), "failed": failed, "any": bool(have)})
    marked = [p for p in people if p["any"]]
    return {
        "subjects": subjects, "people": people, "limit": limit,
        "max": {s: next(iter(m)) if len(m) == 1 else None for s, m in maximums.items()},
        "marked": len(marked), "passed": sum(not p["failed"] for p in marked),
        "average": percent(sum(p["total"] for p in marked), sum(p["max"] for p in marked)),
    }


def page_context(sel):
    return {"sel": sel, "departments": db.departments(), "semesters": SEMESTERS, "exams": exam_names(),
            "even_term": datetime.now().month < 7}


# ---- pages ----

@bp.get("/marks")
@security.staff_required
def index():
    sel = selection()
    if not sel:
        flash("Add a department in Settings first.", "error")
        return redirect(url_for("admin.dashboard"))
    return render_template("marks.html", results=class_results(sel), **page_context(sel))


@bp.route("/marks/enter", methods=["GET", "POST"])
@security.staff_required
def enter():
    sel = selection() or abort(404)
    context = page_context(sel)
    context.update(suggestions=class_subjects(sel), subject="", maximum="100", students=[], values={}, problems={})
    try:
        if not request.values.get("subject", "").strip():
            return render_template("marks_enter.html", **context)
        subject = clean_subject(request.values["subject"])
        students = class_students(sel)
        saved = {r["student_id"]: r for r in db.rows(
            "SELECT m.* FROM marks m JOIN students s ON s.id = m.student_id WHERE s.department = ? AND s.year = ?"
            " AND s.section = ? AND m.semester = ? AND m.exam = ? AND m.subject = ?", *sel.values(), subject)}
        given = request.values.get("max_marks", "").strip()
        if not given:
            given = number(next(iter(saved.values()))["max_marks"]) if saved else "100"
        context.update(subject=subject, students=students, maximum=given, saved=len(saved), values={
            i: "AB" if r["score"] is None else number(r["score"]) for i, r in saved.items()})
        maximum = clean_maximum(given)
    except Invalid as error:
        flash(str(error), "error")
        return render_template("marks_enter.html", **context), 400

    if request.method == "POST":
        values = {s["id"]: request.form[f"m{s['id']}"].strip() for s in students if f"m{s['id']}" in request.form}
        scores, problems = {}, {}
        for student_id, text in values.items():
            try:
                scores[student_id] = clean_score(text, maximum) if text else ""
            except Invalid as error:
                problems[student_id] = str(error)
        if problems:
            flash("Nothing was saved yet. Fix the marks noted below, then save again.", "error")
            context.update(values=values, problems=problems)
            return render_template("marks_enter.html", **context), 400
        changed = {}
        for student_id, score in scores.items():
            if score == "":
                db.get_db().execute(
                    "DELETE FROM marks WHERE student_id = ? AND semester = ? AND exam = ? AND subject = ?",
                    (student_id, sel["semester"], sel["exam"], subject))
            elif store(student_id, sel["semester"], sel["exam"], subject, score, maximum):
                changed[student_id, sel["semester"], sel["exam"]] = {subject}
        announce(changed)
        db.get_db().commit()
        mailer.wake()
        count = sum(score != "" for score in scores.values())
        flash(f"{subject} marks saved for {count} student{'' if count == 1 else 's'}.", "ok")
        return redirect(url_for("marks.index", **sel))
    return render_template("marks_enter.html", **context)


@bp.get("/marks/download")
@security.staff_required
def download():
    """Results for one class. Also works as a fill-in sheet when nothing is entered yet."""
    sel = selection() or abort(404)
    results = class_results(sel)
    subjects = results["subjects"] or class_subjects(sel) or ["Subject 1", "Subject 2"]
    headings = ["Register number", "Name"]
    for s in subjects:
        maximum = results["max"].get(s)
        headings.append(f"{s} ({number(maximum)})" if maximum else s)
    headings += ["Total", "Percentage", "Result"]
    table = []
    for p in results["people"]:
        cells = ["" if e is None else "AB" if e["score"] is None else number(e["score"]) for e in p["cells"]]
        table.append([p["student"]["reg_no"], p["student"]["name"], *(cells or [""] * len(subjects)),
                      *([number(p["total"]), number(p["percent"]), "Fail" if p["failed"] else "Pass"]
                        if p["any"] else ["", "", ""])])
    title = (f"{sel['department']} {year_label(sel['year'])}, section {sel['section']}, "
             f"semester {sel['semester']}, {sel['exam']}")
    name = f"marks-{sel['department']}-year{sel['year']}-{sel['section']}-sem{sel['semester']}-{sel['exam']}"
    return sheets.send_table(name, headings, table, request.args.get("format", "xlsx"), title=title)


@bp.route("/marks/import", methods=["GET", "POST"])
@security.staff_required
def import_file():
    sel = selection() or abort(404)
    context = page_context(sel)
    context["maximum"] = request.form.get("max_marks", "100")
    if request.method == "POST":
        try:
            maximum = clean_maximum(context["maximum"])
            result = import_table(sheets.read_rows(request.files.get("file")), sel, maximum)
            announce(result["changed"])
            db.get_db().commit()
            mailer.wake()
            return render_template("marks_import.html", result=result, **context)
        except Invalid as error:
            db.get_db().rollback()
            flash(str(error), "error")
            return render_template("marks_import.html", **context), 400
    return render_template("marks_import.html", **context)


def _find_student(reg_no):
    reg_no = clean_id(reg_no, "Register number")
    student = db.one("SELECT id, department, year, section FROM students WHERE reg_no = ?", reg_no)
    if not student:
        raise Invalid(f"{reg_no} is not in the student list. Add the student first.")
    return student


def import_table(table, sel, maximum):
    """Accept one row per mark, or one row per student with a column for each subject."""
    needed = ("reg_no", "subject", "marks")
    result = {"saved": 0, "errors": [], "sheets": [], "changed": {}}

    def save(number_, student, semester, exam, subject, text, most):
        if store(student["id"], semester, exam, subject, clean_score(text, most), most):
            result["changed"].setdefault((student["id"], semester, exam), set()).add(subject)
        result["saved"] += 1
        link = {"department": student["department"], "year": student["year"], "section": student["section"],
                "semester": semester, "exam": exam}
        if link not in result["sheets"]:
            result["sheets"].append(link)

    if any(all(k in sheets.columns(row, LIST_FIELDS) for k in needed) for row in table[:15]):
        for line, raw in sheets.to_records(table, LIST_FIELDS, needed):
            try:
                student = _find_student(raw["reg_no"])
                if not raw["marks"]:
                    continue
                save(line, student, clean_semester(raw.get("semester") or sel["semester"]),
                     clean_exam(raw.get("exam") or sel["exam"]), clean_subject(raw["subject"]), raw["marks"],
                     clean_maximum(raw.get("max_marks") or maximum))
            except Invalid as error:
                result["errors"].append((line, str(error)))
        return result

    only_id = {"reg_no": STUDENT_FIELDS["reg_no"]}
    start = next((i for i, row in enumerate(table[:15]) if "reg_no" in sheets.columns(row, only_id)), None)
    if start is None:
        raise Invalid("No register number column was found. Download the class sheet to see the layout.")
    id_column = sheets.columns(table[start], only_id)["reg_no"]
    subjects = {}
    for i, heading in enumerate(table[start]):
        plain = re.sub(r"\s*\((\d+(?:\.\d+)?)\)$", "", heading)
        given = re.search(r"\((\d+(?:\.\d+)?)\)$", heading)
        if i == id_column or not squash(plain) or squash(plain) in NOT_SUBJECTS:
            continue
        # "DBMS (30)" means DBMS out of 30. A small number is part of the name, as in "Maths (2)".
        if given and float(given[1]) >= 5:
            subjects[i] = (clean_subject(plain), clean_maximum(given[1]))
        else:
            subjects[i] = (clean_subject(heading), maximum)
    if not subjects:
        raise Invalid("No subject columns were found beside the register number.")
    for line, cells in enumerate(table[start + 1:], start + 2):
        if not any(cells):
            continue
        try:
            student = _find_student(cells[id_column] if id_column < len(cells) else "")
        except Invalid as error:
            result["errors"].append((line, str(error)))
            continue
        for i, (subject, most) in subjects.items():
            text = cells[i] if i < len(cells) else ""
            if not text:
                continue
            try:
                save(line, student, sel["semester"], sel["exam"], subject, text, most)
            except Invalid as error:
                result["errors"].append((line, f"{subject}: {error}"))
    return result


@bp.get("/my-marks")
@security.role_required("student")
def mine():
    student = own_student()
    return render_template("my_marks.html", s=student, report=student_report(student["id"]),
                           overall=overall_marks(student["id"]), limit=pass_percent())
