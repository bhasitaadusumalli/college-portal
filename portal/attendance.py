"""Attendance by period: daily sheets, calculated percentages and low-attendance alerts."""
import math
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, mailer, notifications, security, sheets
from .marks import class_students, clean_subject, number, percent
from .records import Invalid, year_label
from .timetable import chosen_class, class_entries, editor_name, own_student

bp = Blueprint("attendance", __name__)


def rules():
    return {
        "limit": float(db.setting("attendance_percent", "75")),
        "after": int(db.setting("attendance_after", "10")),  # classes held before anyone counts as low
        "since": db.setting("attendance_since"),             # first day of the semester, or empty for all days
    }


# ---- calculations ----

def work_out(present, held, rule):
    """Percentage, whether it is low, and how many classes in a row would fix it."""
    share = percent(present, held)
    low = held > 0 and held >= rule["after"] and share < rule["limit"]
    needed = None
    if low and rule["limit"] < 100:
        needed = max(1, math.ceil((rule["limit"] * held - 100 * present) / (100 - rule["limit"])))
    return {"present": present, "held": held, "percent": share, "low": low, "needed": needed}


def student_totals(student_ids, rule):
    """Overall attendance for each student id."""
    ids = list(student_ids)
    found = {}
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        found.update({r["student_id"]: r for r in db.rows(
            "SELECT student_id, COUNT(*) held, SUM(present) present FROM attendance WHERE date >= ?"
            f" AND student_id IN ({','.join('?' * len(part))}) GROUP BY student_id", rule["since"], *part)})
    return {i: work_out(found[i]["present"], found[i]["held"], rule) if i in found else work_out(0, 0, rule)
            for i in ids}


def student_attendance(student_id):
    """One student's attendance overall, by subject, and their latest absences."""
    rule = rules()
    subjects = [{"subject": r["subject"], **work_out(r["present"], r["held"], rule)} for r in db.rows(
        "SELECT subject, COUNT(*) held, SUM(present) present FROM attendance WHERE student_id = ? AND date >= ?"
        " GROUP BY subject ORDER BY subject", student_id, rule["since"])]
    absences = db.rows("SELECT date, period, subject FROM attendance WHERE student_id = ? AND date >= ? AND present = 0"
                       " ORDER BY date DESC, period DESC LIMIT 20", student_id, rule["since"])
    return {**student_totals([student_id], rule)[student_id], "subjects": subjects, "absences": absences,
            "limit": rule["limit"]}


def class_summary(sel):
    """Every student in a class with totals for each subject."""
    rule = rules()
    students = class_students(sel)
    cells = {(r["student_id"], r["subject"].lower()): r for r in db.rows(
        "SELECT a.student_id, a.subject, COUNT(*) held, SUM(a.present) present FROM attendance a"
        " JOIN students s ON s.id = a.student_id WHERE s.department = ? AND s.year = ? AND s.section = ?"
        " AND a.date >= ? GROUP BY a.student_id, a.subject", *sel.values(), rule["since"])}
    subjects = {}
    for row in cells.values():
        subjects.setdefault(row["subject"].lower(), row["subject"])
    subjects = sorted(subjects.values(), key=str.lower)
    totals = student_totals([s["id"] for s in students], rule)
    people = [{"student": s, "cells": [cells.get((s["id"], name.lower())) for name in subjects], **totals[s["id"]]}
              for s in students]
    held, present = sum(p["held"] for p in people), sum(p["present"] for p in people)
    return {"subjects": subjects, "people": people, "held": held, "percent": percent(present, held),
            "low": sum(p["low"] for p in people), "limit": rule["limit"], "after": rule["after"],
            "since": rule["since"]}


def college_attendance(show=6):
    """Totals for the staff dashboards, with the students who need attention first."""
    rule = rules()
    people = db.rows(
        "SELECT s.id, s.reg_no, s.name, s.department, s.year, s.section, COUNT(*) held, SUM(a.present) present"
        " FROM attendance a JOIN students s ON s.id = a.student_id WHERE a.date >= ? GROUP BY s.id", rule["since"])
    low = []
    for p in people:
        result = work_out(p["present"], p["held"], rule)
        if result["low"]:
            low.append({**dict(p), **result})
    low.sort(key=lambda p: (p["percent"], p["reg_no"]))
    held = sum(p["held"] for p in people)
    return {"held": held, "percent": percent(sum(p["present"] for p in people), held), "low_count": len(low),
            "low": low[:show], "limit": rule["limit"], "after": rule["after"]}


def taken_on(day):
    """Sheets already saved for one date, by (department, year, section, period)."""
    return {(r["department"], r["year"], r["section"], r["period"]): r for r in db.rows(
        "SELECT s.department, s.year, s.section, a.period, a.subject, COUNT(*) n, SUM(a.present) present,"
        " MAX(a.marked_by) marked_by FROM attendance a JOIN students s ON s.id = a.student_id WHERE a.date = ?"
        " GROUP BY s.department, s.year, s.section, a.period", day)}


# ---- alerts ----

def _send_alerts(totals, rule):
    """Tell each student in `totals` (id -> result) that their attendance is low."""
    ids = list(totals)
    if not ids:
        return 0
    students = [s for s in db.rows("SELECT id, email FROM students") if s["id"] in totals]
    details = {}
    for i in ids:
        t = totals[i]
        text = (f"Your attendance is {number(t['percent'])}%. You attended {t['present']} of {t['held']} classes, "
                f"and the minimum is {number(rule['limit'])}%.")
        if t["needed"]:
            text += (f" Attend the next {t['needed']} class{'' if t['needed'] == 1 else 'es'} without missing any "
                     "to reach the minimum.")
        details[i] = text + " If you think this is wrong, speak to your faculty."
    notifications.send("Low attendance alert", f"Attendance is below the {number(rule['limit'])}% minimum.", students,
                       link="/my-attendance", details=details, automatic=True)
    for i in ids:
        db.get_db().execute("INSERT OR REPLACE INTO attendance_alerts VALUES (?, ?, ?)",
                            (i, totals[i]["percent"], db.now()))
    return len(ids)


def check_low(student_ids):
    """Alert students who have just dropped below the minimum.

    Each student is told once. After they get back above the minimum, a new drop alerts them again.
    """
    rule = rules()
    totals = student_totals(student_ids, rule)
    told = {r["student_id"] for r in db.rows("SELECT student_id FROM attendance_alerts")}
    for i, t in totals.items():
        if i in told and not t["low"]:
            db.get_db().execute("DELETE FROM attendance_alerts WHERE student_id = ?", (i,))
    if db.setting("auto_attendance", "1") != "1":
        return 0
    return _send_alerts({i: t for i, t in totals.items() if t["low"] and i not in told}, rule)


# ---- pages ----

def _class():
    chosen = chosen_class()
    return dict(zip(("department", "year", "section"), chosen)) if chosen else None


def _day(value):
    try:
        day = date.fromisoformat(value) if value else date.today()
    except ValueError:
        raise Invalid("Choose a valid date.")
    if day > date.today():
        raise Invalid("Attendance can't be taken for a future date.")
    return day


@bp.get("/attendance")
@security.staff_required
def index():
    sel = _class()
    if not sel:
        flash("Add a department in Settings first.", "error")
        return redirect(url_for("admin.dashboard"))
    try:
        day = _day(request.args.get("date"))
    except Invalid as error:
        flash(str(error), "error")
        day = date.today()
    entries = class_entries(tuple(sel.values()))
    taken = taken_on(day.isoformat())
    slots = [{"period": p, "entry": entries.get((day.strftime("%A"), p["number"])),
              "taken": taken.get((*sel.values(), p["number"]))} for p in db.active_periods()]
    told = {r["student_id"]: r["sent_at"] for r in db.rows("SELECT * FROM attendance_alerts")}
    return render_template("attendance.html", sel=sel, day=day, slots=slots, summary=class_summary(sel), told=told,
                           departments=db.departments(), today=date.today().isoformat())


@bp.route("/attendance/take", methods=["GET", "POST"])
@security.staff_required
def take():
    sel = _class() or abort(404)
    period = request.values.get("period", type=int)
    slot = next((p for p in db.active_periods() if p["number"] == period), None) or abort(400)
    try:
        day = _day(request.values.get("date"))
    except Invalid as error:
        flash(str(error), "error")
        return redirect(url_for("attendance.index", **sel))
    back = url_for("attendance.index", date=day.isoformat(), **sel)
    students = class_students(sel)
    saved = {r["student_id"]: r for r in db.rows(
        "SELECT a.* FROM attendance a JOIN students s ON s.id = a.student_id WHERE s.department = ? AND s.year = ?"
        " AND s.section = ? AND a.date = ? AND a.period = ?", *sel.values(), day.isoformat(), period)}
    entry = class_entries(tuple(sel.values())).get((day.strftime("%A"), period))
    subject = next(iter(saved.values()))["subject"] if saved else entry["subject"] if entry else ""
    absent = {i for i, r in saved.items() if not r["present"]}
    status = 200
    if request.method == "POST":
        given = {s["id"]: request.form.get(f"a{s['id']}") for s in students}
        given = {i: v for i, v in given.items() if v in ("P", "A")}
        subject, absent = request.form.get("subject", ""), {i for i, v in given.items() if v == "A"}
        try:
            subject = clean_subject(subject)
            if not given:
                raise Invalid("There are no students to save.")
            db.get_db().executemany(
                "INSERT OR REPLACE INTO attendance (student_id, date, period, subject, present, marked_by, marked_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(i, day.isoformat(), period, subject, int(v == "P"), editor_name(), db.now())
                 for i, v in given.items()])
            alerts = check_low(given)
            db.get_db().commit()
            mailer.wake()
            flash(f"{subject}, period {period} saved: {len(given) - len(absent)} present, {len(absent)} absent.", "ok")
            if alerts:
                flash(f"Low attendance alert sent to {alerts} student{'' if alerts == 1 else 's'}.", "warn")
            return redirect(back)
        except Invalid as error:
            db.get_db().rollback()
            flash(str(error), "error")
            status = 400
    subjects = [r["subject"] for r in db.rows(
        "SELECT DISTINCT subject FROM timetable WHERE department = ? AND year = ? AND section = ? ORDER BY subject",
        *sel.values())]
    return render_template("attendance_take.html", sel=sel, day=day, slot=slot, students=students, saved=saved,
                           subject=subject, absent=absent, subjects=subjects, back=back), status


@bp.post("/attendance/clear")
@security.staff_required
def clear():
    """Remove one period's sheet, for example when the class was cancelled."""
    sel = _class() or abort(400)
    try:
        day = _day(request.form.get("date"))
    except Invalid:
        abort(400)
    ids = [s["id"] for s in class_students(sel)]
    db.get_db().executemany("DELETE FROM attendance WHERE student_id = ? AND date = ? AND period = ?",
                            [(i, day.isoformat(), request.form.get("period", type=int)) for i in ids])
    check_low(ids)
    db.get_db().commit()
    mailer.wake()
    flash("That period's attendance was removed.", "ok")
    return redirect(url_for("attendance.index", date=day.isoformat(), **sel))


@bp.post("/attendance/alert")
@security.staff_required
def alert():
    """Send the alert by hand to chosen students who are low."""
    sel = _class() or abort(400)
    rule = rules()
    wanted = {int(v) for v in request.form.getlist("student") if v.isdigit()}
    totals = student_totals([s["id"] for s in class_students(sel) if s["id"] in wanted], rule)
    count = _send_alerts({i: t for i, t in totals.items() if t["low"]}, rule)
    db.get_db().commit()
    mailer.wake()
    flash(f"Low attendance alert sent to {count} student{'' if count == 1 else 's'}." if count
          else "Choose at least one student with low attendance.", "ok" if count else "error")
    return redirect(url_for("attendance.index", **sel))


@bp.get("/attendance/download")
@security.staff_required
def download():
    sel = _class() or abort(404)
    summary = class_summary(sel)
    headings = ["Register number", "Name", *summary["subjects"], "Attended", "Classes held", "Percentage", "Status"]
    table = [[p["student"]["reg_no"], p["student"]["name"],
              *[f"{c['present']} of {c['held']}" if c else "" for c in p["cells"]],
              str(p["present"]), str(p["held"]), number(p["percent"]) if p["held"] else "", "Low" if p["low"] else ""]
             for p in summary["people"]]
    title = f"Attendance: {sel['department']} {year_label(sel['year'])}, section {sel['section']}"
    return sheets.send_table(f"attendance-{sel['department']}-year{sel['year']}-{sel['section']}", headings, table,
                             request.args.get("format", "xlsx"), title=title)


@bp.get("/my-attendance")
@security.role_required("student")
def mine():
    student = own_student()
    return render_template("my_attendance.html", s=student, att=student_attendance(student["id"]))
