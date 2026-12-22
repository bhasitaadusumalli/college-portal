"""SQLite storage: schema, connection handling and small query helpers."""
import sqlite3
from datetime import datetime

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS departments (
    code TEXT PRIMARY KEY COLLATE NOCASE,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS periods (
    number INTEGER PRIMARY KEY,
    starts TEXT NOT NULL DEFAULT '',
    ends TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('student', 'faculty', 'admin')),
    login_id TEXT NOT NULL COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    must_change INTEGER NOT NULL DEFAULT 0,
    password_version INTEGER NOT NULL DEFAULT 1,
    UNIQUE (role, login_id)
);
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY,
    user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    reg_no TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    department TEXT NOT NULL REFERENCES departments(code),
    year INTEGER NOT NULL,
    section TEXT NOT NULL DEFAULT 'A',
    gender TEXT NOT NULL DEFAULT '',
    dob TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    guardian_name TEXT NOT NULL DEFAULT '',
    guardian_phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS students_class ON students (department, year, section);
CREATE TABLE IF NOT EXISTS faculty (
    id INTEGER PRIMARY KEY,
    user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    emp_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    department TEXT NOT NULL REFERENCES departments(code),
    designation TEXT NOT NULL DEFAULT '',
    qualification TEXT NOT NULL DEFAULT '',
    specialization TEXT NOT NULL DEFAULT '',
    subjects TEXT NOT NULL DEFAULT '',
    experience TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    joined TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    photo TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS timetable (
    department TEXT NOT NULL REFERENCES departments(code),
    year INTEGER NOT NULL,
    section TEXT NOT NULL,
    day TEXT NOT NULL,
    period INTEGER NOT NULL,
    subject TEXT NOT NULL,
    faculty TEXT NOT NULL DEFAULT '',
    room TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (department, year, section, day, period)
);
CREATE TABLE IF NOT EXISTS marks (
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    semester INTEGER NOT NULL,
    exam TEXT NOT NULL COLLATE NOCASE,
    subject TEXT NOT NULL COLLATE NOCASE,
    score REAL,  -- empty means absent
    max_marks REAL NOT NULL,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (student_id, semester, exam, subject)
);
CREATE TABLE IF NOT EXISTS attendance (
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    period INTEGER NOT NULL,
    subject TEXT NOT NULL COLLATE NOCASE,
    present INTEGER NOT NULL CHECK (present IN (0, 1)),
    marked_by TEXT NOT NULL DEFAULT '',
    marked_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (student_id, date, period)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS attendance_date ON attendance (date);
CREATE TABLE IF NOT EXISTS attendance_alerts (  -- students already told that their attendance is low
    student_id INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
    percent REAL NOT NULL,
    sent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link TEXT NOT NULL DEFAULT '',
    sender_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    sent_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recipients (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
    faculty_id INTEGER REFERENCES faculty(id) ON DELETE CASCADE,
    detail TEXT NOT NULL DEFAULT '',
    read_at TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    email_status TEXT NOT NULL,  -- queued, sent, failed, missing (no address) or none (email not used)
    email_error TEXT NOT NULL DEFAULT '',
    tries INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS recipients_message ON recipients (message_id);
CREATE INDEX IF NOT EXISTS recipients_student ON recipients (student_id);
CREATE INDEX IF NOT EXISTS recipients_faculty ON recipients (faculty_id);
CREATE INDEX IF NOT EXISTS recipients_email ON recipients (email_status);
"""

DEPARTMENTS = [
    ("CSE", "Computer Science and Engineering"),
    ("IT", "Information Technology"),
    ("ECE", "Electronics and Communication Engineering"),
    ("EEE", "Electrical and Electronics Engineering"),
    ("MECH", "Mechanical Engineering"),
    ("CIVIL", "Civil Engineering"),
]
PERIODS = [
    (1, "09:00", "09:50"), (2, "09:50", "10:40"), (3, "10:55", "11:45"), (4, "11:45", "12:35"),
    (5, "13:20", "14:10"), (6, "14:10", "15:00"), (7, "15:10", "16:00"), (8, "", ""),
]


def connect(path):
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def one(sql, *args):
    return get_db().execute(sql, args).fetchone()


def rows(sql, *args):
    return get_db().execute(sql, args).fetchall()


def setting(key, default=""):
    row = one("SELECT value FROM settings WHERE key = ?", key)
    return row["value"] if row else default


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def departments():
    return rows("SELECT code, name FROM departments ORDER BY code")


def active_periods():
    """Periods with a start time; a period without one is hidden."""
    return rows("SELECT * FROM periods WHERE starts <> '' ORDER BY number")


def insert(table, values):
    """Insert a dict. Table and column names always come from our own code."""
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cur = get_db().execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))
    return cur.lastrowid


def update(table, row_id, values):
    if not values:
        return
    sets = ", ".join(f"{col} = ?" for col in values)
    get_db().execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*values.values(), row_id])


def init_app(app):
    conn = connect(app.config["DATABASE"])
    conn.executescript(SCHEMA)
    if not conn.execute("SELECT 1 FROM settings WHERE key = 'seeded'").fetchone():
        conn.executemany("INSERT OR IGNORE INTO departments VALUES (?, ?)", DEPARTMENTS)
        conn.executemany("INSERT OR IGNORE INTO periods VALUES (?, ?, ?)", PERIODS)
        conn.execute("INSERT INTO settings VALUES ('seeded', '1')")
    conn.commit()
    conn.close()

    @app.teardown_appcontext
    def close(_error):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()
