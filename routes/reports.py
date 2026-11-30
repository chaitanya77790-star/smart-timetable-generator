from flask import Blueprint, render_template, request
from db import one, q
from helpers import CLASS_LABEL, cfg
from security import role
from services.conflict_checker import find_conflicts

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("")
@role("admin")
def index():
    versions = q("select * from timetable_versions order by number desc")
    ver = one("select * from timetable_versions where id=?", (request.args.get("version", type=int),)) or (versions[0] if versions else None)
    tot = cfg()["days"] * cfg()["periods"]
    data = dict(versions=versions, ver=ver, tot=tot, workload=[], rooms=[], subjects=[], conflicts=[])
    if ver:
        v = ver["id"]
        data["workload"] = q("select f.name, f.max_load, (select count(*) from timetable_sessions where version_id=? and faculty_id=f.id) n from faculty f order by f.name", (v,))
        data["rooms"] = q("select r.room_no, r.type, (select count(*) from timetable_sessions where version_id=? and room_id=r.id) n from classrooms r order by r.room_no", (v,))
        data["subjects"] = q(f"""select s.code, s.name, {CLASS_LABEL} clabel, s.weekly_hours,
            (select count(*) from timetable_sessions where version_id=? and subject_id=s.id) n
            from subjects s join academic_classes c on c.id=s.class_id join departments d on d.id=c.dept_id order by 3,2""", (v,))
        data["conflicts"] = find_conflicts(v)
    return render_template("reports.html", **data)
