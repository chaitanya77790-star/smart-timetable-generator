from datetime import date
from flask import Blueprint, g, render_template
from db import now, one, q, run
from helpers import cfg, latest_published
from security import role
from services.conflict_checker import find_conflicts

bp = Blueprint("portal", __name__)


def today(ver, col, val):
    d = date.today().weekday()
    if not ver or val is None or d >= cfg()["days"]:
        return []
    return q(f"""select ts.period, s.name sname, s.code, s.type, f.name fname, r.room_no, d2.code||' S'||c.semester||'-'||c.division clabel
        from timetable_sessions ts join subjects s on s.id=ts.subject_id join faculty f on f.id=ts.faculty_id join classrooms r on r.id=ts.room_id
        join academic_classes c on c.id=ts.class_id join departments d2 on d2.id=c.dept_id
        where ts.version_id=? and ts.{col}=? and ts.day=? order by ts.period""", (ver["id"], val, d))


@bp.route("/dashboard")
@role()
def dashboard():
    u, ver = g.user, latest_published()
    info = dict(ver=ver, today=[], notes=q("select * from notifications where user_id=? order by id desc limit 5", (u["id"],)))
    if u["role"] == "admin":
        info["counts"] = {t: one(f"select count(*) c from {t}")["c"] for t in ("departments", "academic_classes", "students", "faculty", "subjects", "classrooms")}
        latest = one("select * from timetable_versions order by number desc limit 1")
        info["latest"], info["conflicts"] = latest, (find_conflicts(latest["id"]) if latest else [])
        info["logs"] = q("select a.ts, a.action, u.email from audit_logs a left join users u on u.id=a.user_id order by a.id desc limit 8")
    elif u["role"] == "faculty":
        f = one("select * from faculty where user_id=?", (u["id"],))
        info["rec"] = f
        info["today"] = today(ver, "faculty_id", f["id"] if f else None)
        info["load"] = one("select count(*) c from timetable_sessions where version_id=? and faculty_id=?", (ver["id"], f["id"]))["c"] if ver and f else 0
    else:
        s = one("select s.*, d.code||' S'||c.semester||'-'||c.division label from students s join academic_classes c on c.id=s.class_id join departments d on d.id=c.dept_id where s.user_id=?", (u["id"],))
        info["rec"] = s
        info["today"] = today(ver, "class_id", s["class_id"] if s else None)
    return render_template("dashboard.html", **info)


@bp.route("/notifications")
@role()
def notifications():
    rows = q("select * from notifications where user_id=? order by id desc limit 100", (g.user["id"],))
    run("update notifications set read_at=? where user_id=? and read_at is null", (now(), g.user["id"]))
    return render_template("notifications.html", rows=rows)
