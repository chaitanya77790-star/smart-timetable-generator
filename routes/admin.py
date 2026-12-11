import sqlite3
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash
from db import now, one, q, qt, run
from helpers import CLASS_LABEL as _CL, DAYS, cfg
import re

CLASS_LABEL = _CL  # academic year is stored and displayed separately for students
from security import audit, role, strong
from services import import_service

bp = Blueprint("admin", __name__, url_prefix="/admin")
TYPES = [("theory", "Theory"), ("practical", "Practical")]
ROOMS = [("classroom", "Classroom"), ("lab", "Laboratory")]
OPTS = {"depts": "select id, name label from departments order by name",
        "classes": f"select c.id, {CLASS_LABEL} label from academic_classes c join departments d on d.id=c.dept_id order by 2",
        "faculty": "select id, name||' ('||code||')' label from faculty order by name"}
ENT = {
    "departments": dict(title="Departments", table="departments", cols=["Name", "Code", "Head of department"],
                        fields=[("name", "Department name", "text", None), ("code", "Code", "text", None), ("hod", "Head of department", "text", None)],
                        sql="select id, name, code, hod from departments order by name"),
    "classes": dict(title="Classes and divisions", table="academic_classes", cols=["Dept", "Semester", "Division", "Year", "Students"],
                    fields=[("dept_id", "Department", "select", "depts"), ("semester", "Semester", "number", None), ("division", "Division", "text", None),
                            ("year", "Academic year", "text", None), ("strength", "Student count", "number", None)],
                    sql="select c.id, d.code, c.semester, c.division, c.year, c.strength from academic_classes c join departments d on d.id=c.dept_id order by 2,3,4"),
    "students": dict(title="Students", table="students", cols=["Name", "Enrollment", "Class", "Pursuing year", "Mail ID", "Account"],
                     fields=[("name", "Full name", "text", None), ("enrollment", "Enrollment number", "text", None),
                             ("class_id", "Class", "select", "classes"),
                             ("pursuing_year", "Pursuing year", "select", [("First Year", "First Year"), ("Second Year", "Second Year"), ("Third Year", "Third Year")]),
                             ("mail_id", "Mail ID", "email", None)],
                     sql=f"select s.id, s.name, s.enrollment, {CLASS_LABEL}, case when c.semester in (1,2) then 'First Year' when c.semester in (3,4) then 'Second Year' when c.semester in (5,6) then 'Third Year' else 'Semester '||c.semester end, coalesce(u.email, s.mail_id, '-'), case when s.user_id is null then 'Not linked' else 'Linked' end from students s join academic_classes c on c.id=s.class_id join departments d on d.id=c.dept_id left join users u on u.id=s.user_id order by s.name, s.academic_year"),
    "faculty": dict(title="Faculty", table="faculty", cols=["Code", "Name", "Email", "Dept", "Weekly limit", "Account"],
                    fields=[("code", "Faculty ID", "text", None), ("name", "Full name", "text", None), ("email", "Email", "text", None),
                            ("dept_id", "Department", "select", "depts"), ("max_load", "Max hours per week", "number", None)],
                    sql="select f.id, f.code, f.name, f.email, d.code, f.max_load, case when f.user_id is null then 'Not registered' else 'Linked' end from faculty f join departments d on d.id=f.dept_id order by f.code"),
    "subjects": dict(title="Subjects", table="subjects", cols=["Code", "Subject", "Class", "Type", "Hours/week", "Faculty"],
                     fields=[("code", "Subject code", "text", None), ("name", "Subject name", "text", None), ("class_id", "Class", "select", "classes"),
                             ("type", "Type", "select", TYPES), ("weekly_hours", "Hours per week", "number", None), ("faculty_id", "Faculty", "select", "faculty")],
                     sql=f"select s.id, s.code, s.name, {CLASS_LABEL}, s.type, s.weekly_hours, f.name from subjects s join academic_classes c on c.id=s.class_id join departments d on d.id=c.dept_id join faculty f on f.id=s.faculty_id order by 4,2"),
    "classrooms": dict(title="Classrooms and labs", table="classrooms", cols=["Room", "Building", "Type", "Capacity"],
                       fields=[("room_no", "Room number", "text", None), ("building", "Building", "text", None), ("type", "Type", "select", ROOMS), ("capacity", "Seating capacity", "number", None)],
                       sql="select id, room_no, building, type, capacity from classrooms order by room_no"),
}
DEPS = {"departments": [("academic_classes", "dept_id"), ("faculty", "dept_id")],
        "classes": [("students", "class_id"), ("subjects", "class_id"), ("timetable_sessions", "class_id")],
        "faculty": [("subjects", "faculty_id"), ("timetable_sessions", "faculty_id")],
        "subjects": [("timetable_sessions", "subject_id")], "classrooms": [("timetable_sessions", "room_id")], "students": []}


def options(spec):
    return {n: (o if isinstance(o, list) else [(r["id"], r["label"]) for r in q(OPTS[o])]) for n, _, t, o in spec["fields"] if t == "select"}


@bp.route("/<ent>")
@role("admin")
def crud(ent):
    spec = ENT.get(ent) or abort(404)
    edit = one(f"select * from {spec['table']} where id=?", (request.args.get("edit", type=int),)) if request.args.get("edit") else None
    if edit and ent == "students":
        edit = dict(edit)
        cls = one("select semester from academic_classes where id=?", (edit["class_id"],))
        sem = cls["semester"] if cls else 0
        edit["pursuing_year"] = "First Year" if sem in (1, 2) else "Second Year" if sem in (3, 4) else "Third Year" if sem in (5, 6) else ""
        linked_email = one("select email from users where id=?", (edit.get("user_id"),)) if edit.get("user_id") else None
        edit["mail_id"] = (linked_email["email"] if linked_email else edit.get("mail_id")) or ""
    return render_template("crud.html", ent=ent, spec=spec, rows=qt(spec["sql"]), edit=edit, options=options(spec))


@bp.post("/<ent>/save")
@role("admin")
def save(ent):
    spec = ENT.get(ent) or abort(404)
    f, vals, back = request.form, [], redirect(url_for("admin.crud", ent=ent))
    if ent == "students":
        name = f.get("name", "").strip()
        enrollment = f.get("enrollment", "").strip()
        class_id = f.get("class_id", "").strip()
        pursuing_year = f.get("pursuing_year", "").strip()
        mail_id = f.get("mail_id", "").strip().lower()
        if not name or not enrollment or not class_id.isdigit() or pursuing_year not in ("First Year", "Second Year", "Third Year") or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail_id):
            flash("Enter a name, enrollment number, class, pursuing year, and valid mail ID.", "e")
            return back
        cls = one("select id, semester, year from academic_classes where id=?", (int(class_id),))
        expected_year = "First Year" if cls and cls["semester"] in (1, 2) else "Second Year" if cls and cls["semester"] in (3, 4) else "Third Year" if cls and cls["semester"] in (5, 6) else None
        if not cls or expected_year != pursuing_year:
            flash("The selected pursuing year must match the selected class.", "e")
            return back
        account = one("select id, role from users where email=?", (mail_id,))
        if account and account["role"] != "student":
            flash("That mail ID is already used by a non-student account.", "e")
            return back
        uid = account["id"] if account else None
        rid = f.get("id", type=int)
        try:
            if rid:
                run("update students set name=?, enrollment=?, class_id=?, academic_year=?, mail_id=?, user_id=? where id=?",
                    (name, enrollment, int(class_id), cls["year"], mail_id, uid, rid))
            else:
                run("insert into students(name,enrollment,class_id,academic_year,mail_id,user_id) values(?,?,?,?,?,?)",
                    (name, enrollment, int(class_id), cls["year"], mail_id, uid))
            audit(f"Students: {'updated' if rid else 'added'} {name}")
            flash("Student saved.", "o")
        except Exception as e:
            flash("That enrollment number or mail ID could not be saved. Check for duplicates.", "e")
        return back
    for n, label, t, o in spec["fields"]:
        v = f.get(n, "").strip()
        if not v:
            flash(f"{label} is required.", "e")
            return back
        if t == "number" or (t == "select" and not isinstance(o, list)):
            if not v.isdigit() or int(v) < 1:
                flash(f"{label} must be a positive number.", "e")
                return back
            v = int(v)
        elif t == "select" and v not in [x for x, _ in o]:
            flash(f"Choose a valid {label.lower()}.", "e")
            return back
        vals.append(v)
    cols, rid = [n for n, *_ in spec["fields"]], f.get("id", type=int)
    try:
        if rid:
            run(f"update {spec['table']} set " + ",".join(f"{c}=?" for c in cols) + " where id=?", (*vals, rid))
        else:
            run(f"insert into {spec['table']}({','.join(cols)}) values({','.join('?' * len(cols))})", vals)
        audit(f"{spec['title']}: {'updated' if rid else 'added'} {vals[0]}")
        flash("Saved.", "o")
    except Exception as e:
        duplicate = "unique" in str(e).lower() or "duplicate" in str(e).lower() or e.__class__.__name__ == "IntegrityError"
        flash("That code, number, or combination already exists." if duplicate else "Could not save this record. Please check the values and try again.", "e")
    return back


@bp.post("/<ent>/delete/<int:rid>")
@role("admin")
def delete(ent, rid):
    spec = ENT.get(ent) or abort(404)
    for tbl, col in DEPS[ent]:
        if one(f"select 1 from {tbl} where {col}=?", (rid,)):
            flash("Cannot delete: other records still use this item (remove those first, or delete old timetable versions).", "e")
            return redirect(url_for("admin.crud", ent=ent))
    run(f"delete from {spec['table']} where id=?", (rid,))
    audit(f"{spec['title']}: deleted record {rid}")
    flash("Deleted.", "o")
    return redirect(url_for("admin.crud", ent=ent))


def _import(kind, func, ent):
    f = request.files.get("file")
    back = redirect(url_for("admin.crud", ent=ent))
    if not f:
        flash("Choose a CSV file.", "e")
        return back
    update = bool(request.form.get("update"))
    res = func(f.read().decode("utf-8-sig", "ignore"), update)
    if res["error"]:
        flash(res["error"], "e")
        return back
    extra = f", {res['classes']} new class(es) created" if res["classes"] else ""
    audit(f"Imported {kind}: {res['added']} added, {res['updated']} updated, {res['skipped']} skipped")
    flash(f"{kind.capitalize()} import: {res['added']} added, {res['updated']} updated, {res['skipped']} skipped{extra}.", "o" if res["added"] or res["updated"] else "e")
    for note in res["notes"][:6]:
        flash(note, "e")
    if len(res["notes"]) > 6:
        flash(f"...and {len(res['notes']) - 6} more notes.", "e")
    return back


@bp.post("/students/import")
@role("admin")
def import_students():
    return _import("students", import_service.import_students, "students")


@bp.post("/faculty/import")
@role("admin")
def import_faculty():
    return _import("faculty", import_service.import_faculty, "faculty")


@bp.route("/settings", methods=["GET", "POST"])
@role("admin")
def settings():
    if request.method == "POST":
        f = request.form
        try:
            hh, mm = f["start"].split(":")
            new = {"days": f.get("days", type=int), "periods": f.get("periods", type=int), "brk": f.get("brk", type=int),
                   "start": int(hh) * 60 + int(mm), "dur": f.get("dur", type=int), "brk_len": f.get("brk_len", type=int)}
            year = f.get("year", "").strip()
            if not re.fullmatch(r"\d{4}-\d{2}", year):
                raise ValueError
            if not (5 <= new["days"] <= 6 and 2 <= new["periods"] <= 10 and 0 <= new["brk"] <= new["periods"] and 20 <= new["dur"] <= 180 and 0 <= new["brk_len"] <= 120):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            flash("Please enter valid timetable settings.", "e")
            return redirect(url_for("admin.settings"))
        for k, v in new.items():
            run("update settings set v=? where k=?", (str(v), k))
        run("update settings set v=? where k='college'", (f.get("college", "").strip()[:80],))
        run("update settings set v=? where k='year'", (year,))
        audit("Settings changed")
        flash("Settings saved. Generate a new timetable draft to apply them.", "o")
        return redirect(url_for("admin.settings"))
    return render_template("settings.html")


@bp.route("/availability", methods=["GET", "POST"])
@role("admin")
def availability():
    fac = q("select id, name from faculty order by name")
    fid = request.values.get("f", type=int) or (fac[0]["id"] if fac else None)
    c = cfg()
    if request.method == "POST" and fid:
        run("delete from unavailability where faculty_id=?", (fid,))
        for d in range(c["days"]):
            for p in range(c["periods"]):
                if request.form.get(f"u{d}_{p}"):
                    run("insert into unavailability values(?,?,?)", (fid, d, p))
        audit(f"Availability updated for faculty {fid}")
        flash("Availability saved.", "o")
        return redirect(url_for("admin.availability", f=fid))
    busy = {(r["day"], r["period"]) for r in q("select day, period from unavailability where faculty_id=?", (fid,))}
    return render_template("availability.html", fac=fac, fid=fid, busy=busy)


@bp.route("/users")
@role("admin")
def users():
    return render_template("users.html", rows=q("select id, name, email, role, status, created_at from users order by role, name"))


@bp.post("/users/create")
@role("admin")
def create_admin():
    f = request.form
    name, email, pw = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("password", "")
    if not name or "@" not in email or not strong(pw):
        flash("Enter a name, a valid email, and a strong password (8+ characters, letters and numbers).", "e")
    elif one("select 1 from users where email=?", (email,)):
        flash("That email is already in use.", "e")
    else:
        run("insert into users(name,email,pw,role,created_at) values(?,?,?,'admin',?)", (name, email, generate_password_hash(pw), now()))
        audit(f"Created admin account {email}")
        flash("Admin account created.", "o")
    return redirect(url_for("admin.users"))


@bp.post("/users/<int:uid>/status")
@role("admin")
def user_status(uid):
    u = one("select * from users where id=?", (uid,))
    if not u or uid == g.user["id"]:
        flash("You cannot change your own account status.", "e")
    else:
        new = "disabled" if u["status"] == "active" else "active"
        run("update users set status=? where id=?", (new, uid))
        audit(f"Account {u['email']} set to {new}")
        flash(f"Account {new}.", "o")
    return redirect(url_for("admin.users"))


@bp.route("/audit")
@role("admin")
def audit_log():
    return render_template("audit.html", rows=q("select a.ts, a.action, u.email from audit_logs a left join users u on u.id=a.user_id order by a.id desc limit 200"))
