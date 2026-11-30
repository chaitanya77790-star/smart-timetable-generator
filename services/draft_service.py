"""Builds a draft timetable for the current academic year (used by the Generate button and the first start)."""
from db import now, one, q, run
import db as database
from helpers import CLASS_LABEL, cfg
from security import audit
from services.conflict_checker import find_conflicts
from services.notification_service import notify_everyone
from services.timetable_generator import generate, validate


def create_draft(created_by, note="Generated automatically"):
    """Returns (version_id, number, unplaced_messages, problems). version_id is None when the inputs are invalid."""
    c = cfg()
    classes = [dict(r) for r in q(f"select c.*, {CLASS_LABEL} label from academic_classes c join departments d on d.id=c.dept_id where c.year=?", (c["year"],))]
    ids = {x["id"] for x in classes}
    subjects = [dict(r) for r in q("select * from subjects") if r["class_id"] in ids]
    rooms = [dict(r) for r in q("select * from classrooms")]
    probs = validate(c, classes, subjects, [dict(r) for r in q("select * from faculty")], rooms)
    if probs:
        return None, None, [], probs
    unavail = {(r["faculty_id"], r["day"], r["period"]) for r in q("select * from unavailability")}
    sessions, msgs = generate(c, classes, subjects, rooms, unavail)
    num = (one("select max(number) m from timetable_versions")["m"] or 0) + 1
    vid = run("insert into timetable_versions(number,status,created_by,created_at,note) values(?,?,?,?,?)", (num, "draft", created_by, now(), note))
    conn = database.get_db()
    conn.executemany("insert into timetable_sessions(version_id,class_id,subject_id,faculty_id,room_id,day,period) values(?,?,?,?,?,?,?)",
                     [(vid, s["class_id"], s["subject_id"], s["faculty_id"], s["room_id"], s["day"], s["period"]) for s in sessions])
    conn.commit()
    return vid, num, msgs, []


def bootstrap():
    """On the very first start, generate and publish a timetable so the app opens with a ready timetable."""
    row = one("select v from settings where k='bootstrap'")
    if not row or row["v"] != "1":
        return
    run("update settings set v='0' where k='bootstrap'")
    admin = one("select id from users where role='admin' order by id limit 1")
    vid, num, msgs, probs = create_draft(admin["id"], "Generated automatically at first start")
    if vid and not msgs and not find_conflicts(vid):
        run("update timetable_versions set status='published' where id=?", (vid,))
        notify_everyone(f"Timetable version {num} has been published.")
        audit(f"Published version {num} (first start)", admin["id"])
