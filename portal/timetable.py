"""Class timetables. All staff can change them; students see their own class."""
import re
from datetime import datetime

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from . import db, security, sheets
from .records import (DAYS, ROMAN, TIMETABLE_FIELDS, Invalid, add_department, clean_day, clean_section, clean_text,
                      clean_year, find_department, squash, year_label)

bp = Blueprint("timetable", __name__)


def own_student():
    return db.one("SELECT * FROM students WHERE user_id = ?", g.user["id"]) or abort(404)


def editor_name():
    if g.user["role"] == "faculty":
        person = db.one("SELECT name FROM faculty WHERE user_id = ?", g.user["id"])
        if person:
            return person["name"]
    return g.user["login_id"]


def chosen_class():
    """The (department, year, section) being viewed. Students always get their own."""
    if g.user["role"] == "student":
        student = own_student()
        return student["department"], student["year"], student["section"]
    department = find_department(db.get_db(), request.values.get("department", ""))
    if not department:
        home = None
        if g.user["role"] == "faculty":
            home = db.one("SELECT department FROM faculty WHERE user_id = ?", g.user["id"])
        first = home or db.one("SELECT code AS department FROM departments ORDER BY code")
        if not first:
            return None
        department = first["department"]
    try:
        return (department, clean_year(request.values.get("year") or 1),
                clean_section(request.values.get("section")))
    except Invalid:
        abort(400)


def class_entries(chosen):
    found = db.rows("SELECT * FROM timetable WHERE department = ? AND year = ? AND section = ?", *chosen)
    return {(e["day"], e["period"]): e for e in found}


def class_url(chosen):
    return url_for("timetable.index", department=chosen[0], year=chosen[1], section=chosen[2])


@bp.get("/timetable")
@security.role_required()
def index():
    chosen = chosen_class()
    if not chosen:
        flash("Add a department in Settings before making a timetable.", "error")
        return redirect(url_for("admin.dashboard"))
    entries = class_entries(chosen)
    latest = max(entries.values(), key=lambda e: e["updated_at"], default=None)
    names = [r["name"] for r in db.rows("SELECT name FROM faculty ORDER BY name")] if g.user["role"] != "student" else []
    return render_template("timetable.html", chosen=chosen, entries=entries, days=DAYS, latest=latest,
                           periods=db.active_periods(), departments=db.departments(), faculty_names=names)


def _store(chosen, day, period, subject, faculty, room):
    db.get_db().execute(
        "INSERT OR REPLACE INTO timetable VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (*chosen, day, period, subject, faculty, room, editor_name(), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))


@bp.post("/timetable/cell")
@security.staff_required
def save_cell():
    chosen = chosen_class() or abort(400)
    try:
        day = clean_day(request.form.get("day", ""))
    except Invalid:
        abort(400)
    period = request.form.get("period", type=int)
    if period not in [p["number"] for p in db.active_periods()]:
        abort(400)
    subject, faculty, room = (clean_text(request.form.get(k), 100) for k in ("subject", "faculty", "room"))
    conn = db.get_db()
    if not subject:
        if faculty or room:
            flash("Enter a subject for this period.", "error")
            return redirect(class_url(chosen))
        conn.execute("DELETE FROM timetable WHERE department = ? AND year = ? AND section = ? AND day = ?"
                     " AND period = ?", (*chosen, day, period))
        flash(f"{day} period {period} cleared.", "ok")
    else:
        _store(chosen, day, period, subject, faculty, room)
        flash(f"{day} period {period} saved.", "ok")
        clash = db.one(
            "SELECT * FROM timetable WHERE faculty = ? COLLATE NOCASE AND day = ? AND period = ?"
            " AND NOT (department = ? AND year = ? AND section = ?)", faculty, day, period, *chosen) if faculty else None
        if clash:
            flash(f"{faculty} also has {clash['department']} {year_label(clash['year'])} {clash['section']} at this "
                  "time. Change one of them if that is a mistake.", "warn")
    conn.commit()
    return redirect(class_url(chosen))


@bp.post("/timetable/clear")
@security.staff_required
def clear():
    chosen = chosen_class() or abort(400)
    db.get_db().execute("DELETE FROM timetable WHERE department = ? AND year = ? AND section = ?", chosen)
    db.get_db().commit()
    flash("The timetable for this class was cleared.", "ok")
    return redirect(class_url(chosen))


@bp.get("/timetable/download")
@security.role_required()
def download():
    chosen = chosen_class() or abort(404)
    entries, periods = class_entries(chosen), db.active_periods()
    headings = ["Day"] + [f"{p['number']} ({p['starts']}-{p['ends']})" for p in periods]
    table = []
    for day in DAYS:
        cells = [day]
        for p in periods:
            e = entries.get((day, p["number"]))
            parts = [e["subject"], e["faculty"], e["room"]] if e else []
            while parts and not parts[-1]:
                parts.pop()
            cells.append("\n".join(part or "-" for part in parts))
        table.append(cells)
    title = f"{chosen[0]} {year_label(chosen[1])}, section {chosen[2]}"
    return sheets.send_table(f"timetable-{chosen[0]}-year{chosen[1]}-{chosen[2]}", headings, table,
                             request.args.get("format", "xlsx"), title=title)


@bp.route("/timetable/import", methods=["GET", "POST"])
@security.staff_required
def import_file():
    chosen = chosen_class()
    if not chosen:
        return redirect(url_for("timetable.index"))
    context = {"chosen": chosen, "departments": db.departments(), "fields": TIMETABLE_FIELDS}
    if request.method == "POST":
        try:
            table = sheets.read_rows(request.files.get("file"), expand_merged=True)
            result = import_table(table, chosen)
            db.get_db().commit()
            return render_template("timetable_import.html", result=result, **context)
        except Invalid as error:
            db.get_db().rollback()
            flash(str(error), "error")
            return render_template("timetable_import.html", **context), 400
    return render_template("timetable_import.html", **context)


def _period_number(text, periods):
    """Read a heading such as '1', 'Period 2', 'III', '3 (10:55-11:45)' or '9:00-9:50'."""
    text = str(text).strip().lower()
    match = re.match(r"(?:period|hour|p|h)?\s*[-.]?\s*(\d{1,2})(?:st|nd|rd|th)?(?=$|\s|\()", text)
    if match:
        number = int(match[1])
    else:
        bare = re.sub(r"^(period|hour)", "", squash(text))
        number = ROMAN.get(bare)
    if number is None:
        clock = re.match(r"(\d{1,2})[:.](\d{2})", text)
        if clock:
            for p in periods:
                hour, minute = p["starts"].split(":")
                if (int(hour) % 12, int(minute)) == (int(clock[1]) % 12, int(clock[2])):
                    return p["number"]
        return None
    return number if number in [p["number"] for p in periods] else None


def import_table(table, chosen):
    """Accept either a weekly grid or a list with one class per row."""
    periods = db.active_periods()
    needed = ("day", "period", "subject")
    if not any(all(key in sheets.columns(row, TIMETABLE_FIELDS) for key in needed) for row in table[:15]):
        # Not a list, so use the row that looks most like a row of period headings.
        start, columns = 0, {}
        for index, row in enumerate(table[:15]):
            found = {i: n for i, cell in enumerate(row) if i and (n := _period_number(cell, periods))}
            if len(found) > len(columns):
                start, columns = index, found
        if len(columns) >= 2:
            return _import_grid(table, start, columns, chosen)
    return _import_list(sheets.to_records(table, TIMETABLE_FIELDS, needed), chosen, periods)


def _import_grid(table, start, columns, chosen):
    days, saved = [], 0
    for row in table[start + 1:]:
        # The day may not be in the very first column.
        before = [c for c in row[:min(columns)] if c]
        try:
            day = clean_day(before[0]) if before else None
        except Invalid:
            day = None
        if not day or day in days:
            continue
        days.append(day)
        db.get_db().execute(
            "DELETE FROM timetable WHERE department = ? AND year = ? AND section = ? AND day = ?", (*chosen, day))
        for index, period in columns.items():
            text = row[index] if index < len(row) else ""
            parts = [clean_text(p, 100) for p in re.split(r"\n|\s\|\s", text)]
            parts = ["" if p == "-" else p for p in parts] + ["", "", ""]
            if parts[0]:
                _store(chosen, day, period, *parts[:3])
                saved += 1
    if not days:
        raise Invalid("No weekday names were found in the first column of this timetable.")
    return {"saved": saved, "errors": [], "classes": [chosen], "new_departments": []}


def _import_list(records, chosen, periods):
    conn = db.get_db()
    result = {"saved": 0, "errors": [], "classes": [], "new_departments": []}
    for number, raw in records:
        try:
            year = clean_year(raw.get("year") or chosen[1])
            section = clean_section(raw.get("section") or chosen[2])
            day = clean_day(raw["day"])
            period = _period_number(raw["period"], periods)
            subject = clean_text(raw["subject"], 100)
            if not period:
                raise Invalid(f"Period '{raw['period'][:20]}' is not in the period list in Settings.")
            if not subject:
                raise Invalid("Subject is required.")
            department = chosen[0]
            if raw.get("department"):
                department = find_department(conn, raw["department"])
                if not department:
                    department = add_department(conn, raw["department"])
                    result["new_departments"].append(department)
            target = (department, year, section)
            _store(target, day, period, subject, clean_text(raw.get("faculty"), 100), clean_text(raw.get("room"), 100))
            result["saved"] += 1
            if target not in result["classes"]:
                result["classes"].append(target)
        except Invalid as error:
            result["errors"].append((number, str(error)))
    return result
