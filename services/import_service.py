"""CSV import for students and faculty, with an optional "update existing records" mode."""
import csv
import io
import re
import sqlite3
from werkzeug.security import generate_password_hash
from db import now, one, run
from helpers import cfg
from security import strong

STUDENT_COLS = ["sr_no", "first_name", "last_name", "user_id_mail", "password", "trade_branch_name", "pursuing_course_year", "enrollment_number"]
FACULTY_COLS = ["name", "faculty_id", "branch", "email", "password"]
SEMESTER = {"first year": 1, "second year": 3, "third year": 5, "fourth year": 7, "final year": 7}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
WEAK = "password is too weak (needs 8+ characters with letters and numbers)"


def _rows(text, cols):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    head = [h.strip().lower() for h in (reader.fieldnames or []) if h]
    missing = [c for c in cols if c not in head]
    if missing:
        return None, missing
    return [{k.strip().lower(): (v or "").strip() for k, v in row.items() if k and isinstance(v, (str, type(None)))} for row in reader], []


def _result():
    return {"added": 0, "updated": 0, "skipped": 0, "classes": 0, "notes": [], "error": None}


def _new_user(name, email, pw, role):
    return run("insert into users(name,email,pw,role,created_at) values(?,?,?,?,?)", (name, email, generate_password_hash(pw), role, now()))


def _set_password(uid, name, pw):
    if pw:
        run("update users set name=?, pw=?, sv=sv+1 where id=?", (name, generate_password_hash(pw), uid))  # sv+1 signs the user out
    else:
        run("update users set name=? where id=?", (name, uid))


def _class_id(year, branch, course_year):
    """Find the class (division A) for the year, branch, and course year; create it if it does not exist yet."""
    d = one("select id from departments where code=?", (branch,))
    sem = SEMESTER.get(course_year.lower())
    if not d or not sem or not re.fullmatch(r"\d{4}-\d{2}", year):
        return None, 0
    c = one("select id from academic_classes where dept_id=? and semester=? and division='A' and year=?", (d["id"], sem, year))
    if c:
        return c["id"], 0
    return run("insert into academic_classes(dept_id,semester,division,year,strength) values(?,?,'A',?,60)", (d["id"], sem, year)), 1


def _student_header(value):
    """Normalize the student CSV headings used by the student-data sheet."""
    key = re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower()).strip("_")
    aliases = {
        "sr_no": "sr_no", "serial_no": "sr_no", "first_name": "first_name", "last_name": "last_name",
        "user_id_mail": "user_id_mail", "userid_mail": "user_id_mail", "email": "user_id_mail", "mail": "user_id_mail",
        "password": "password", "trade_branch_name": "trade_branch_name", "trade_branch": "trade_branch_name",
        "branch": "trade_branch_name", "pursuing_course_year": "pursuing_course_year", "pursuing_year": "pursuing_course_year",
        "course_year": "pursuing_course_year", "enrollment_number": "enrollment_number", "enrollment_no": "enrollment_number",
        "enrollment": "enrollment_number"
    }
    return aliases.get(key, key)


def import_students(text, update=False):
    res = _result()
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    headers = {h: _student_header(h) for h in (reader.fieldnames or []) if h}
    required = ["first_name", "last_name", "user_id_mail", "password", "trade_branch_name", "pursuing_course_year", "enrollment_number"]
    missing = [c for c in required if c not in headers.values()]
    if missing:
        res["error"] = "The file must contain: Sr No, First Name, Last Name, User ID/mail, Password, Trade/Branch Name, Pursuing Course Year, Enrollment number. Missing: " + ", ".join(missing)
        return res
    from helpers import cfg
    current_academic_year = cfg().get("year")
    for n, raw in enumerate(reader, start=2):
        r = {headers[k]: (v or "").strip() for k, v in raw.items() if k in headers}
        def skip(why):
            res["skipped"] += 1
            res["notes"].append(f"Row {n}: {why}")
        first, last = r.get("first_name", ""), r.get("last_name", "")
        name, email, pw = f"{first} {last}".strip(), r.get("user_id_mail", "").lower(), r.get("password", "")
        enrol, branch_raw, course_year = r.get("enrollment_number", ""), r.get("trade_branch_name", ""), r.get("pursuing_course_year", "")
        branch_row = one("select code from departments where upper(code)=upper(?) or lower(name)=lower(?)", (branch_raw, branch_raw)) if branch_raw else None
        branch = branch_row["code"] if branch_row else branch_raw.upper()
        if not first or not last or not EMAIL.match(email):
            skip("first name, last name, or valid User ID/mail is missing")
            continue
        if not enrol:
            skip("enrollment number is missing")
            continue
        if pw and not strong(pw):
            skip(WEAK)
            continue
        cid, made = _class_id(current_academic_year, branch, course_year)
        if not cid:
            skip("unknown branch or pursuing course year (use First Year, Second Year, or Third Year)")
            continue
        user = one("select * from users where email=?", (email,))
        if user and user["role"] != "student":
            skip("this email belongs to a non-student account")
            continue
        stu = one("select * from students where enrollment=?", (enrol,))
        if not stu and user:
            stu = one("select * from students where user_id=?", (user["id"],))
        try:
            if stu and not update:
                skip("student already exists (tick the update box to change existing records)")
                continue
            res["classes"] += made
            if user:
                _set_password(user["id"], name, pw)
                uid = user["id"]
            else:
                uid = _new_user(name, email, pw, "student") if pw else None
            if stu:
                run("update students set name=?, enrollment=?, class_id=?, user_id=?, academic_year=?, mail_id=? where id=?", (name, enrol, cid, uid, current_academic_year, email, stu["id"]))
                res["updated"] += 1
            else:
                run("insert into students(name,enrollment,class_id,user_id,academic_year,mail_id) values(?,?,?,?,?,?)", (name, enrol, cid, uid, current_academic_year, email))
                res["added"] += 1
        except Exception:
            skip("duplicate enrollment number or email")
    return res


def import_faculty(text, update=False):
    rows, missing = _rows(text, FACULTY_COLS)
    res = _result()
    if rows is None:
        res["error"] = "The file must have these columns: " + ", ".join(FACULTY_COLS) + ". Missing: " + ", ".join(missing)
        return res
    for n, r in enumerate(rows, start=2):
        def skip(why):
            res["skipped"] += 1
            res["notes"].append(f"Row {n}: {why}")
        name, code, email, pw = r["name"], r["faculty_id"], r["email"].lower(), r["password"]
        d = one("select id from departments where code=?", (r["branch"].upper(),))
        if not (name and code and d):
            skip("name or faculty_id is missing, or the branch is unknown")
            continue
        if email and not EMAIL.match(email):
            skip("email is invalid")
            continue
        if pw and not strong(pw):
            skip(WEAK)
            continue
        fac = one("select * from faculty where code=?", (code,))
        if fac and not update:
            skip("faculty ID already exists (tick the update box to change existing records)")
            continue
        try:
            if fac:
                run("update faculty set name=?, email=?, dept_id=? where id=?", (name, email, d["id"], fac["id"]))
                fid, res["updated"] = fac["id"], res["updated"] + 1
            else:
                fid, res["added"] = run("insert into faculty(code,name,email,dept_id,max_load) values(?,?,?,?,20)", (code, name, email, d["id"])), res["added"] + 1
            link = True
            rec = one("select user_id from faculty where id=?", (fid,))
            user = one("select * from users where email=?", (email,)) if email else None
            if user and user["role"] != "faculty":
                res["notes"].append(f"Row {n}: this email belongs to a non-faculty account, so no login was changed")
            elif user:
                if update:
                    _set_password(user["id"], name, pw)
                if link and not rec["user_id"]:
                    run("update faculty set user_id=? where id=?", (user["id"], fid))
            elif email and pw and link:
                run("update faculty set user_id=? where id=?", (_new_user(name, email, pw, "faculty"), fid))
        except Exception:
            skip("duplicate faculty ID or email")
    return res
