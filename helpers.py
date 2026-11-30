from flask import g, request
from db import one, q

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
CLASS_LABEL = "d.code||' S'||c.semester||'-'||c.division"


def cfg():
    r = {x["k"]: x["v"] for x in q("select * from settings")}
    out = {k: int(r[k]) for k in ("days", "periods", "brk", "start", "dur", "brk_len")}
    out["college"] = r.get("college", "")
    out["year"] = r.get("year", "")
    return out


def hhmm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def slot_times(c):
    """Return the time label of every period."""
    t, out = c["start"], []
    for p in range(c["periods"]):
        if c["brk"] and p == c["brk"]:
            t += c["brk_len"]
        out.append(f"{hhmm(t)}\u2013{hhmm(t + c['dur'])}")
        t += c["dur"]
    return out, ""


def break_label(c):
    if not c["brk"] or c["brk"] >= c["periods"]:
        return ""
    s = c["start"] + c["brk"] * c["dur"]
    return f"{hhmm(s)}\u2013{hhmm(s + c['brk_len'])}"


def latest_published():
    return one("select * from timetable_versions where status='published' order by number desc limit 1")


def entities(v):
    if v == "c":  # only classes of the current academic year
        rows = q(f"select c.id, {CLASS_LABEL} label from academic_classes c join departments d on d.id=c.dept_id where c.year=? order by 2", (cfg()["year"],))
    else:
        rows = q({"f": "select id, name||' ('||code||')' label from faculty order by name",
                  "r": "select id, room_no label from classrooms order by room_no"}[v])
    return [(r["id"], r["label"]) for r in rows]


def cells(version_id, v, e):
    col = {"c": "ts.class_id", "f": "ts.faculty_id", "r": "ts.room_id"}[v]
    rows = q(f"""select ts.id, ts.day, ts.period, ts.class_id, ts.subject_id, ts.faculty_id, ts.room_id,
        s.name sname, s.code scode, s.type stype, f.name fname, r.room_no, {CLASS_LABEL} clabel
        from timetable_sessions ts join subjects s on s.id=ts.subject_id join faculty f on f.id=ts.faculty_id
        join classrooms r on r.id=ts.room_id join academic_classes c on c.id=ts.class_id join departments d on d.id=c.dept_id
        where ts.version_id=? and {col}=?""", (version_id, e))
    return {(r["day"], r["period"]): r for r in rows}


def scope():
    """Which timetable the current user may see: (view type, entity id, version)."""
    u, a = g.user, request.args
    if u["role"] == "student":
        s = one("select class_id from students where user_id=?", (u["id"],))
        return "c", (s["class_id"] if s else None), latest_published()
    if u["role"] == "faculty":
        f = one("select id from faculty where user_id=?", (u["id"],))
        return "f", (f["id"] if f else None), latest_published()
    v = a.get("v", "c")
    v = v if v in ("c", "f", "r") else "c"
    vid = a.get("version", type=int)
    ver = one("select * from timetable_versions where id=?", (vid,)) if vid else (
        latest_published() or one("select * from timetable_versions order by number desc limit 1"))
    ids = [i for i, _ in entities(v)]
    e = a.get("e", type=int)
    if e not in ids:
        e = ids[0] if ids else None
    return v, e, ver
