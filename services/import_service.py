"""CSV import for students and faculty, with an optional "update existing records" mode."""
import csv
import io
import re
import sqlite3
from werkzeug.security import generate_password_hash
from db import now, one, run
from helpers import cfg
from security import strong

STUDENT_COLS = ["academic_year", "first_name", "last_name", "email", "password", "branch", "course_year"]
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


def import_students(text, update=False):
    rows, missing = _rows(text, STUDENT_COLS)
    res = _result()
    if rows is None:
        res["error"] = "The file must have these columns: " + ", ".join(STUDENT_COLS) + ". Missing: " + ", ".join(missing)
        return res
    for n, r in enumerate(rows, start=2):
        def skip(why):
            res["skipped"] += 1
            res["notes"].append(f"Row {n}: {why}")
        name, email, pw, branch = f"{r['first_name']} {r['last_name']}".strip(), r["email"].lower(), r["password"], r["branch"].upper()
        if not r["first_name"] or not EMAIL.match(email):
            skip("name is missing or email is invalid")
            continue
        if pw and not strong(pw):
            skip(WEAK)
            continue
        cid, made = _class_id(r["academic_year"], branch, r["course_year"])
        if not cid:
            skip("unknown branch, course year, or academic year")
            continue
        user = one("select * from users where email=?", (email,))
        if user and user["role"] != "student":
            skip("this email belongs to a non-student account")
            continue
        num = re.search(r"\.(\d{3})@", email)
        enrol = f"{branch}-{num.group(1)}" if num else email.split("@")[0]
        stu = one("select * from students where user_id=?", (user["id"],)) if user else one("select * from students where enrollment=?", (enrol,))
        try:
            if stu and not update:
                skip("student already exists (tick the update box to change existing records)")
                continue
            res["classes"] += made
            if stu:
                run("update students set name=?, class_id=?, academic_year=? where id=?", (name, cid, r["academic_year"], stu["id"]))
                uid = user["id"] if user else (_new_user(name, email, pw, "student") if pw else None)
                if user:
                    _set_password(user["id"], name, pw)
                elif uid:
                    run("update students set user_id=? where id=?", (uid, stu["id"]))
                res["updated"] += 1
            else:
                uid = user["id"] if user else (_new_user(name, email, pw, "student") if pw else None)
                if user:
                    _set_password(user["id"], name, pw)
                run("insert into students(name,enrollment,class_id,user_id,academic_year) values(?,?,?,?,?)", (name, enrol, cid, uid, r["academic_year"]))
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
