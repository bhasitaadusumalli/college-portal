"""Reading and writing CSV and Excel files."""
import csv
import io
import re
from datetime import date, datetime

from flask import send_file
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .records import Invalid, add_department, find_department, squash

MAX_ROWS = 20000
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    # Undo the protective apostrophe added by _safe() on export.
    return text[1:] if re.match(r"'[=+\-@]", text) else text


def read_rows(upload, expand_merged=False):
    """Return the first sheet of an uploaded file as a list of text rows."""
    if not upload or not upload.filename:
        raise Invalid("Choose a CSV or Excel file first.")
    name = upload.filename.lower()
    data = upload.read()
    if name.endswith(".csv"):
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        first = text.split("\n", 1)[0]
        delimiter = max(",;\t", key=first.count)
        try:
            out = [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]
        except csv.Error:
            raise Invalid("This CSV file could not be read. Save it again as CSV and retry.")
    elif name.endswith((".xlsx", ".xlsm")):
        try:
            book = load_workbook(io.BytesIO(data), read_only=not expand_merged, data_only=True)
            sheet = book.worksheets[0]
            if expand_merged:
                # A lab shown as one merged cell should fill every period it covers.
                for area in list(sheet.merged_cells.ranges):
                    value = sheet.cell(area.min_row, area.min_col).value
                    sheet.unmerge_cells(str(area))
                    for row in sheet.iter_rows(area.min_row, area.max_row, area.min_col, area.max_col):
                        for cell in row:
                            cell.value = value
            else:
                sheet.reset_dimensions()
            out = []
            for row in sheet.iter_rows(values_only=True):
                out.append([_cell(c) for c in row])
                if len(out) > MAX_ROWS:
                    break
        except Exception:
            raise Invalid("This Excel file could not be opened. Save it again as .xlsx and retry.")
    elif name.endswith(".xls"):
        raise Invalid("This is the old Excel format. In Excel, choose Save As, pick .xlsx, and upload that file.")
    else:
        raise Invalid("Only CSV (.csv) and Excel (.xlsx) files can be imported.")
    if len(out) > MAX_ROWS:
        raise Invalid(f"This file has more than {MAX_ROWS} rows. Split it into smaller files.")
    if not any(any(row) for row in out):
        raise Invalid("This file is empty.")
    return out


def columns(row, fields):
    """Map field keys to column positions for a possible heading row."""
    headings = [squash(cell) for cell in row]
    found = {}
    for key, (label, aliases) in fields.items():
        for wanted in [squash(label), *aliases]:
            if wanted in headings:
                found[key] = headings.index(wanted)
                break
    return found


def to_records(table, fields, required):
    """Find the heading row and yield (file row number, {field: text}) pairs."""
    best = {}
    for start, row in enumerate(table[:15]):
        found = columns(row, fields)
        if all(key in found for key in required):
            records = []
            for number, cells in enumerate(table[start + 1:], start + 2):
                if any(cells):
                    records.append((number, {k: cells[i] if i < len(cells) else "" for k, i in found.items()}))
            if not records:
                raise Invalid("The file has headings but no rows under them.")
            return records
        if len(found) > len(best):
            best = found
    missing = ", ".join(fields[key][0] for key in required if key not in best)
    raise Invalid(f"These column headings are missing: {missing}. Download the template to see the layout.")


def _safe(value):
    """Stop spreadsheet programs from running exported text as a formula."""
    text = "" if value is None else str(value)
    if text[:1] in "=+-@\t\r" and text and not re.fullmatch(r"[+-]?\d+", text):
        return "'" + text
    return text


def send_table(filename, headings, data, fmt, title=None):
    """Send rows as a CSV or Excel download."""
    filename = re.sub(r"[^A-Za-z0-9_-]+", "-", filename).strip("-")
    data = [[_safe(v) for v in row] for row in data]
    if fmt != "xlsx":
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(headings)
        writer.writerows(data)
        # The byte-order mark lets Excel recognise UTF-8 names.
        return send_file(io.BytesIO(out.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                         as_attachment=True, download_name=f"{filename}.csv")

    book = Workbook()
    sheet = book.active
    sheet.title = "Sheet1"
    if title:
        sheet.append([title])
        sheet["A1"].font = Font(bold=True, size=14)
    sheet.append(headings)
    head = sheet.max_row
    for row in data:
        sheet.append(row)
    line = Side(style="thin", color="C9CED6")
    for row in sheet.iter_rows(min_row=head):
        for cell in row:
            cell.border = Border(left=line, right=line, top=line, bottom=line)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.number_format = "@"
            if cell.row == head:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor="E8ECF1")
    for index in range(1, len(headings) + 1):
        longest = max([len(str(headings[index - 1]))] + [
            max(map(len, str(r[index - 1]).split("\n"))) for r in data if index <= len(r)])
        sheet.column_dimensions[get_column_letter(index)].width = min(max(longest + 2, 11), 36)
    sheet.freeze_panes = sheet.cell(head + 1, 2)
    out = io.BytesIO()
    book.save(out)
    out.seek(0)
    return send_file(out, mimetype=XLSX_TYPE, as_attachment=True, download_name=f"{filename}.xlsx")


def import_people(db, records, table, id_field, clean):
    """Add or update one person per row. Good rows are saved even when others fail.

    Blank cells never erase details already on record.
    """
    result = {"added": 0, "updated": 0, "errors": [], "new_departments": [], "new_ids": []}
    for number, raw in records:
        try:
            filled = {k: v for k, v in raw.items() if v}
            if id_field not in filled:
                raise Invalid("The ID is missing.")
            person_id = clean({id_field: filled[id_field]}, required=())[id_field]
            existing = db.execute(f"SELECT id FROM {table} WHERE {id_field} = ?", (person_id,)).fetchone()
            values = clean(filled, required=()) if existing else clean(filled)
            if "department" in values:
                code = find_department(db, values["department"])
                if not code:
                    code = add_department(db, values["department"])
                    result["new_departments"].append(code)
                values["department"] = code
            if existing:
                values.pop(id_field)
                if values:
                    sets = ", ".join(f"{k} = ?" for k in values)
                    db.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*values.values(), existing["id"]])
                result["updated"] += 1
            else:
                marks = ", ".join("?" for _ in values)
                cur = db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", list(values.values()))
                result["added"] += 1
                result["new_ids"].append(cur.lastrowid)
        except Invalid as error:
            result["errors"].append((number, str(error)))
    return result
