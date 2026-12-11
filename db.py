import csv
import os
import re
import secrets
import sqlite3
from datetime import datetime
from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
create table if not exists settings(k text primary key, v text);
create table if not exists users(id integer primary key, name text not null, email text unique not null, pw text not null, role text not null, status text not null default 'active', sv integer not null default 0, created_at text);
create table if not exists departments(id integer primary key, name text not null, code text unique not null, hod text);
create table if not exists academic_classes(id integer primary key, dept_id integer not null, semester integer not null, division text not null, year text not null, strength integer not null, unique(dept_id, semester, division, year));
create table if not exists students(id integer primary key, name text not null, enrollment text unique not null, class_id integer not null, user_id integer, academic_year text, mail_id text);
create table if not exists faculty(id integer primary key, code text unique not null, name text not null, email text, dept_id integer not null, max_load integer not null, user_id integer);
create table if not exists subjects(id integer primary key, code text unique not null, name text not null, class_id integer not null, type text not null, weekly_hours integer not null, faculty_id integer not null);
create table if not exists classrooms(id integer primary key, room_no text unique not null, building text not null, type text not null, capacity integer not null);
create table if not exists unavailability(faculty_id integer, day integer, period integer, primary key(faculty_id, day, period));
create table if not exists timetable_versions(id integer primary key, number integer, status text, created_by integer, created_at text, note text);
create table if not exists timetable_sessions(id integer primary key, version_id integer not null, class_id integer not null, subject_id integer not null, faculty_id integer not null, room_id integer not null, day integer not null, period integer not null);
create table if not exists notifications(id integer primary key, user_id integer, message text, created_at text, read_at text);
create table if not exists password_resets(id integer primary key, user_id integer, token_hash text, expires_at text, used_at text);
create table if not exists audit_logs(id integer primary key, user_id integer, action text, ts text);
"""

class PGCursor:
    def __init__(self, cursor): self.cursor = cursor; self.lastrowid = None
    def fetchone(self): return self.cursor.fetchone()
    def fetchall(self): return self.cursor.fetchall()
    def __iter__(self): return iter(self.cursor)

class PGConnection:
    def __init__(self, raw): self.raw = raw
    def execute(self, sql, args=()):
        import psycopg2.extras
        # Only tables with generated integer IDs can use lastrowid. settings has no id.
        m = re.match(r"\s*insert\s+into\s+([a-zA-Z_]+)", sql, re.I)
        table = m.group(1).lower() if m else None
        needs_id = bool(m and table not in ("settings", "unavailability") and " returning " not in sql.lower())
        query = sql.rstrip().rstrip(';')
        if needs_id:
            query += " RETURNING id"
        cur = self.raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(query.replace("?", "%s"), args)
        wrapped = PGCursor(cur)
        if needs_id:
            row = cur.fetchone()
            wrapped.lastrowid = row["id"] if row else None
        return wrapped
    def executemany(self, sql, args):
        cur = self.raw.cursor(); cur.executemany(sql.replace("?", "%s"), args); return PGCursor(cur)
    def commit(self): self.raw.commit()
    def rollback(self): self.raw.rollback()
    def close(self): self.raw.close()
    def executescript(self, sql):
        for statement in sql.split(';'):
            if statement.strip(): self.execute(statement)


def _connect(database):
    if database.startswith(('postgres://', 'postgresql://')):
        import psycopg2
        raw = psycopg2.connect(database)
        return PGConnection(raw)
    return sqlite3.connect(database)


def now():
    return datetime.now().isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        g.db = _connect(current_app.config["DATABASE"])
        if not current_app.config["DATABASE"].startswith(('postgres://', 'postgresql://')):
            g.db.row_factory = sqlite3.Row
    return g.db


def q(sql, a=()):
    return get_db().execute(sql, a).fetchall()


def qt(sql, a=()):
    """Rows as plain tuples (identical on SQLite and PostgreSQL). PostgreSQL rows are dicts, which hide duplicate column names."""
    conn = get_db()
    if hasattr(conn, "raw"):  # PostgreSQL wrapper
        cur = conn.raw.cursor()
        cur.execute(sql.replace("?", "%s"), a)
        rows = cur.fetchall()
        cur.close()
        return rows
    return [tuple(r) for r in conn.execute(sql, a).fetchall()]


def one(sql, a=()):
    return get_db().execute(sql, a).fetchone()


def run(sql, a=()):
    c = get_db()
    try:
        cur = c.execute(sql, a)
        c.commit()
    except Exception:
        c.rollback()  # on PostgreSQL a failed statement would otherwise block every later query
        raise
    return cur.lastrowid


def init_app(app):
    @app.teardown_appcontext
    def _close(_):
        d = g.pop("db", None)
        if d:
            d.close()
    c = _connect(app.config["DATABASE"])
    if app.config["DATABASE"].startswith(('postgres://', 'postgresql://')):
        pg_schema = re.sub(r"id integer primary key", "id serial primary key", SCHEMA, flags=re.I)
        c.executescript(pg_schema)
    else:
        c.executescript(SCHEMA)
    # Safe schema upgrade for existing databases.
    if app.config["DATABASE"].startswith(('postgres://', 'postgresql://')):
        has_year = c.execute("select 1 from information_schema.columns where table_name='students' and column_name='academic_year'").fetchone()
    else:
        has_year = any(row[1] == "academic_year" for row in c.execute("pragma table_info(students)").fetchall())
    if not has_year:
        c.execute("alter table students add column academic_year text")
    if app.config["DATABASE"].startswith(('postgres://', 'postgresql://')):
        has_mail_id = c.execute("select 1 from information_schema.columns where table_name='students' and column_name='mail_id'").fetchone()
    else:
        has_mail_id = any(row[1] == "mail_id" for row in c.execute("pragma table_info(students)").fetchall())
    if not has_mail_id:
        c.execute("alter table students add column mail_id text")
    c.execute("update students set academic_year=(select year from academic_classes where academic_classes.id=students.class_id) where academic_year is null")
    c.execute("update students set mail_id=(select email from users where users.id=students.user_id) where mail_id is null and user_id is not null")
    # Upgrade legacy branch-number enrollments to STU-YY-BRANCH-RANDOM.
    legacy_rows = c.execute("select s.id, s.academic_year, d.code from students s join academic_classes ac on ac.id=s.class_id join departments d on d.id=ac.dept_id where s.enrollment not like ?", ("STU-%",)).fetchall()
    for row in legacy_rows:
        sid, academic_year, branch = (row[0], row[1], row[2]) if not isinstance(row, dict) else (row["id"], row["academic_year"], row["code"])
        yy = str(academic_year or CURRENT_YEAR)[:4][-2:]
        while True:
            enrollment = f"STU-{yy}-{branch}-{secrets.randbelow(9000) + 1000}"
            exists = c.execute("select 1 from students where enrollment=?", (enrollment,)).fetchone()
            if not exists:
                break
        c.execute("update students set enrollment=? where id=?", (enrollment, sid))
    if not c.execute("select 1 from users").fetchone():
        seed(c)
    c.commit()
    c.close()


DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CURRENT_YEAR = "2026-27"
DEPTS = [("COMP", "Computer Engineering"), ("IT", "Information Technology"), ("MECH", "Mechanical Engineering"),
         ("AU", "Automobile Engineering"), ("CIVIL", "Civil Engineering")]
SEMESTER = {"Second Year": 3, "Third Year": 5}  # odd semester is running in Nov
HOURS = [4, 3, 3, 3, 2]  # four theory subjects and one practical per class
SUBJECTS = {
    ("COMP", "Second Year"): ["Data Structures", "Database Management", "Operating Systems", "Discrete Mathematics", "Data Structures Lab"],
    ("COMP", "Third Year"): ["Computer Networks", "Software Engineering", "Web Technologies", "Theory of Computation", "Web Technologies Lab"],
    ("IT", "Second Year"): ["Object Oriented Programming", "Database Systems", "Digital Electronics", "Engineering Mathematics", "OOP Lab"],
    ("IT", "Third Year"): ["Cloud Computing", "Information Security", "Data Analytics", "Mobile Computing", "Data Analytics Lab"],
    ("MECH", "Second Year"): ["Thermodynamics", "Strength of Materials", "Fluid Mechanics", "Engineering Drawing", "Machine Shop Lab"],
    ("MECH", "Third Year"): ["Machine Design", "Heat Transfer", "Manufacturing Processes", "Industrial Engineering", "Thermal Lab"],
    ("AU", "Second Year"): ["Automotive Engines", "Vehicle Dynamics", "Auto Electrical Systems", "Material Science", "Engine Lab"],
    ("AU", "Third Year"): ["Transmission Systems", "Vehicle Maintenance", "Automotive Electronics", "Hybrid Vehicles", "Vehicle Testing Lab"],
    ("CIVIL", "Second Year"): ["Surveying", "Building Materials", "Structural Mechanics", "Fluid Mechanics", "Surveying Lab"],
    ("CIVIL", "Third Year"): ["Concrete Technology", "Geotechnical Engineering", "Transportation Engineering", "Estimating and Costing", "Concrete Lab"],
}


def _demo_hash(p):
    """Faster hash for the many demo accounts so the first start is quick. Users who change a password get the stronger default."""
    return generate_password_hash(p, method="pbkdf2:sha256:100000")


def _csv(name):
    with open(os.path.join(DATA, name), newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def seed(c):
    """Loads the college data from data/*.csv and adds sample subjects and rooms."""
    c.executemany("insert into settings values(?,?)", [("days", "5"), ("periods", "6"), ("brk", "3"), ("start", "540"), ("dur", "60"),
                  ("brk_len", "30"), ("college", "Government Polytechnic"), ("year", CURRENT_YEAR), ("bootstrap", "1")])
    dept = {}
    for code, name in DEPTS:
        dept[code] = c.execute("insert into departments(name,code) values(?,?)", (name, code)).lastrowid
    faculty = _csv("faculty.csv")
    fid = {}
    for r in faculty:
        fid[r["faculty_id"]] = c.execute("insert into faculty(code,name,email,dept_id,max_load) values(?,?,?,?,20)",
                                         (r["faculty_id"], r["name"], r["email"], dept[r["branch"]])).lastrowid
        if r["faculty_id"].endswith("01"):
            c.execute("update departments set hod=? where id=?", (r["name"], dept[r["branch"]]))
    cls = {}
    for year in (CURRENT_YEAR, "2025-26"):
        for code, _ in DEPTS:
            for cy, sem in SEMESTER.items():
                cls[(year, code, cy)] = c.execute("insert into academic_classes(dept_id,semester,division,year,strength) values(?,?,?,?,60)",
                                                  (dept[code], sem, "A", year)).lastrowid
    c.executemany("insert into classrooms(room_no,building,type,capacity) values(?,?,?,?)",
                  [(f"R10{i}", "Main", "classroom", 60) for i in range(1, 9)] +
                  [("COMP Lab", "Tech", "lab", 60), ("IT Lab", "Tech", "lab", 60), ("Mech Workshop", "Workshop", "lab", 60),
                   ("Auto Lab", "Workshop", "lab", 60), ("Civil Lab", "Workshop", "lab", 60)])
    for code, _ in DEPTS:  # subjects for the current academic year, taught by that department's 4 faculty
        team = [fid[f"FAC27{code}0{i}"] for i in range(1, 5)]
        for cy, sem in SEMESTER.items():
            for i, (name, hrs) in enumerate(zip(SUBJECTS[(code, cy)], HOURS)):
                teacher = team[i] if i < 4 else team[0 if cy == "Second Year" else 2]
                c.execute("insert into subjects(code,name,class_id,type,weekly_hours,faculty_id) values(?,?,?,?,?,?)",
                          (f"{code}{sem}0{i + 1}", name, cls[(CURRENT_YEAR, code, cy)], "practical" if i == 4 else "theory", hrs, teacher))
    c.execute("insert into users(name,email,pw,role,created_at) values(?,?,?,?,?)",
              ("Admin", "admin@college.edu", generate_password_hash("Admin@123"), "admin", now()))
    for r in _csv("students.csv"):
        uid = c.execute("insert into users(name,email,pw,role,created_at) values(?,?,?,'student',?)",
                        (f"{r['first_name']} {r['last_name']}", r["email"], _demo_hash(r["password"]), now())).lastrowid
        yy = r["academic_year"][:4][-2:]
        enrollment = f"STU-{yy}-{r['branch']}-{secrets.randbelow(9000) + 1000}"
        c.execute("insert into students(name,enrollment,class_id,user_id,academic_year) values(?,?,?,?,?)",
                  (f"{r['first_name']} {r['last_name']}", enrollment, cls[(r["academic_year"], r["branch"], r["course_year"])], uid, r["academic_year"]))
    # One faculty login per email; prefer the current-year FAC27 password.
    accounts = {}
    for r in faculty:
        if r["email"] not in accounts or r["faculty_id"].startswith("FAC27"):
            accounts[r["email"]] = r
    user_ids = {}
    for email, r in accounts.items():
        user_ids[email] = c.execute("insert into users(name,email,pw,role,created_at) values(?,?,?,'faculty',?)",
                                    (r["name"], email, _demo_hash(r["password"]), now())).lastrowid
    for r in faculty:
        c.execute("update faculty set user_id=? where id=?", (user_ids[r["email"]], fid[r["faculty_id"]]))
