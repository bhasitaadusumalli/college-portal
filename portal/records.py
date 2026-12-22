"""Field definitions and cleaning rules shared by the web forms and file imports."""
import re
from datetime import datetime

YEARS = (1, 2, 3, 4)
SECTION_DEFAULT = "A"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


class Invalid(ValueError):
    """A problem with entered data, worded for the person who entered it."""


# key -> (label, other column headings accepted in imported files, best match first)
STUDENT_FIELDS = {
    "reg_no": ("Register number", ["regno", "registernumber", "registerno", "registrationnumber",
               "registrationno", "registerednumber", "registeredno", "hallticketnumber", "hallticketno",
               "htno", "usn", "rollnumber", "rollno", "studentid"]),
    "name": ("Name", ["name", "studentname", "fullname", "nameofthestudent", "nameofstudent"]),
    "department": ("Department", ["department", "dept", "branch", "departmentname", "deptname"]),
    "year": ("Year", ["year", "yearofstudy", "studyyear", "currentyear"]),
    "section": ("Section", ["section", "sec"]),
    "gender": ("Gender", ["gender", "sex"]),
    "dob": ("Date of birth", ["dateofbirth", "dob", "birthdate"]),
    "email": ("Email", ["email", "emailid", "emailaddress", "mailid", "mail", "studentemail"]),
    "phone": ("Phone", ["phone", "phonenumber", "phoneno", "mobile", "mobilenumber", "mobileno",
              "contactnumber", "contactno", "contact", "studentmobile", "studentphone"]),
    "guardian_name": ("Parent or guardian", ["parentorguardian", "guardianname", "guardian", "parentname",
                      "fathername", "fathersname", "nameofthefather", "mothername", "mothersname"]),
    "guardian_phone": ("Guardian phone", ["guardianphone", "guardianmobile", "parentphone", "parentmobile",
                       "parentmobileno", "parentcontact", "parentphoneno", "fathermobile", "fathermobileno",
                       "fatherphone"]),
    "address": ("Address", ["address", "permanentaddress", "residentialaddress"]),
}
FACULTY_FIELDS = {
    "emp_id": ("Employee ID", ["employeeid", "empid", "facultyid", "staffid", "employeenumber", "employeeno",
               "empno", "employeecode", "empcode", "facultycode", "staffcode"]),
    "name": ("Name", ["name", "facultyname", "fullname", "employeename", "staffname", "nameofthefaculty"]),
    "department": ("Department", ["department", "dept", "branch", "departmentname", "deptname"]),
    "designation": ("Designation", ["designation", "position", "title"]),
    "qualification": ("Qualification", ["qualification", "qualifications", "highestqualification"]),
    "specialization": ("Specialization", ["specialization", "specialisation", "areaofspecialization"]),
    "subjects": ("Subjects", ["subjects", "subject", "subjectshandled", "subjecthandled", "subjectstaught"]),
    "experience": ("Experience (years)", ["experienceyears", "experience", "yearsofexperience",
                   "totalexperience", "exp"]),
    "email": ("Email", ["email", "emailid", "emailaddress", "mailid", "mail"]),
    "phone": ("Phone", ["phone", "phonenumber", "phoneno", "mobile", "mobilenumber", "mobileno",
              "contactnumber", "contactno", "contact"]),
    "joined": ("Date of joining", ["dateofjoining", "doj", "joiningdate", "joined"]),
    "bio": ("About", ["about", "bio", "profile"]),
}
TIMETABLE_FIELDS = {
    "department": ("Department", ["department", "dept", "branch"]),
    "year": ("Year", ["year"]),
    "section": ("Section", ["section", "sec"]),
    "day": ("Day", ["day", "weekday"]),
    "period": ("Period", ["period", "periodno", "periodnumber", "hour"]),
    "subject": ("Subject", ["subject", "subjectname", "course"]),
    "faculty": ("Faculty", ["faculty", "facultyname", "staff", "teacher", "handledby"]),
    "room": ("Room", ["room", "roomno", "roomnumber", "venue", "classroom"]),
}


def year_label(year):
    return {1: "1st year", 2: "2nd year", 3: "3rd year", 4: "4th year"}.get(year, f"Year {year}")


def squash(value):
    """Lower-case letters and digits only, for forgiving comparisons."""
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def clean_text(value, limit=300):
    return re.sub(r"[ \t]+", " ", str(value or "").replace("\r\n", "\n")).strip()[:limit]


def clean_id(value, label):
    value = re.sub(r"\s+", "", str(value or "")).upper()
    if re.fullmatch(r"\d(\.\d+)?E\+?\d+", value):
        raise Invalid(f"{label} {value} was shortened by Excel. Format that column as Text and save again.")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9/_-]{0,29}", value):
        raise Invalid(f"{label} should use only letters, numbers, / - or _ (up to 30).")
    return value


def clean_year(value):
    text = re.sub(r"year|yr", "", str(value or "").lower()).strip(" .-")
    words = {"first": 1, "second": 2, "third": 3, "fourth": 4, "final": YEARS[-1]}
    digits = re.fullmatch(r"(\d)(st|nd|rd|th)?", text)
    year = int(digits[1]) if digits else words.get(text) or ROMAN.get(text)
    if year not in YEARS:
        raise Invalid(f"Year should be {YEARS[0]} to {YEARS[-1]}.")
    return year


def clean_section(value):
    value = re.sub(r"\s+", "", str(value or "")).upper() or SECTION_DEFAULT
    if not re.fullmatch(r"[A-Z0-9-]{1,6}", value):
        raise Invalid("Section should be a short letter or number, such as A.")
    return value


def clean_date(value, label):
    text = str(value or "").strip()
    if not text:
        return ""
    # Day comes before month, as dates are written in India.
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d %B %Y", "%d-%m-%y",
                    "%d/%m/%y"):
        try:
            parsed = datetime.strptime(text, pattern).date()
        except ValueError:
            continue
        if not 1920 <= parsed.year <= datetime.now().year:
            break
        return parsed.isoformat()
    raise Invalid(f"{label} '{text[:30]}' is not a valid date. Use day-month-year, such as 25-08-2005.")


def clean_email(value):
    value = str(value or "").strip().lower()
    if value and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise Invalid(f"'{value[:60]}' is not a valid email address.")
    return value[:200]


def clean_phone(value, label):
    value = re.sub(r"[\s().-]", "", str(value or ""))
    if value and not re.fullmatch(r"\+?\d{7,15}", value):
        raise Invalid(f"{label} should have 7 to 15 digits.")
    return value


def clean_gender(value):
    text = str(value or "").strip().lower()
    return {"": "", "m": "Male", "male": "Male", "f": "Female", "female": "Female"}.get(text, "Other")


def clean_day(value):
    text = squash(value)
    for day in DAYS:
        if len(text) >= 3 and day.lower().startswith(text[:3]):
            return day
    raise Invalid(f"'{str(value)[:30]}' is not a weekday from Monday to Saturday.")


def _clean(raw, fields, rules, required):
    """Apply each rule, collecting every problem so they can be fixed in one go."""
    out, problems = {}, []
    for key, (label, _aliases) in fields.items():
        if key not in raw:
            continue
        value = raw[key]
        if not str(value or "").strip() and key in required:
            problems.append(f"{label} is required.")
            continue
        try:
            out[key] = rules[key](value) if key in rules else clean_text(value, 1000 if key == "bio" else 300)
        except Invalid as error:
            problems.append(str(error))
    problems += [f"{fields[key][0]} is required." for key in required if key not in raw]
    if problems:
        raise Invalid(" ".join(problems))
    return out


def clean_student(raw, required=("reg_no", "name", "department", "year")):
    return _clean(raw, STUDENT_FIELDS, {
        "reg_no": lambda v: clean_id(v, "Register number"),
        "year": clean_year,
        "section": clean_section,
        "gender": clean_gender,
        "dob": lambda v: clean_date(v, "Date of birth"),
        "email": clean_email,
        "phone": lambda v: clean_phone(v, "Phone"),
        "guardian_phone": lambda v: clean_phone(v, "Guardian phone"),
    }, required)


def clean_faculty(raw, required=("emp_id", "name", "department")):
    return _clean(raw, FACULTY_FIELDS, {
        "emp_id": lambda v: clean_id(v, "Employee ID"),
        "email": clean_email,
        "phone": lambda v: clean_phone(v, "Phone"),
        "joined": lambda v: clean_date(v, "Date of joining"),
    }, required)


def find_department(db, value):
    """Match a department by code or full name, ignoring case, spaces and punctuation."""
    def key(text):
        return squash(str(text).replace("&", " and "))
    wanted = key(value)
    for row in db.execute("SELECT code, name FROM departments"):
        if wanted and wanted in (key(row["code"]), key(row["name"])):
            return row["code"]
    return None


def add_department(db, value):
    """Add a department met for the first time in an imported file."""
    name = clean_text(value, 80)
    if not squash(name):
        raise Invalid("Department is required.")
    code = name.upper()
    if len(code) > 10:
        words = [w for w in re.findall(r"[A-Za-z0-9]+", name) if w.lower() not in ("and", "of", "the", "in")]
        code = "".join(w[0] for w in words).upper()
        if len(code) < 2 or db.execute("SELECT 1 FROM departments WHERE code = ?", (code,)).fetchone():
            code = name.upper()
    db.execute("INSERT INTO departments VALUES (?, ?)", (code, name))
    return code


def require_department(db, value):
    code = find_department(db, value)
    if not code:
        raise Invalid("Choose a department from the list.")
    return code
