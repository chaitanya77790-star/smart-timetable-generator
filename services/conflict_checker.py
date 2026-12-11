from db import one, q
from helpers import CLASS_LABEL, DAYS, cfg


def _name(col, k):
    if col == "faculty_id":
        return one("select name n from faculty where id=?", (k,))["n"]
    if col == "room_id":
        return one("select room_no n from classrooms where id=?", (k,))["n"]
    return one(f"select {CLASS_LABEL} n from academic_classes c join departments d on d.id=c.dept_id where c.id=?", (k,))["n"]



def find_conflicts(version_id):
    out = []

    for col, lab in (("faculty_id", "Faculty"), ("room_id", "Room"), ("class_id", "Class")):
        for r in q(
            f"select {col} k, day, period, count(*) n "
            f"from timetable_sessions where version_id=? "
            f"group by 1,2,3 having count(*)>1",
            (version_id,)
        ):
            out.append(
                f"{lab} {_name(col, r['k'])} is booked {r['n']} times "
                f"on {DAYS[r['day']]} P{r['period'] + 1}."
            )

    for r in q("""select f.name, ts.day, ts.period
                  from timetable_sessions ts
                  join unavailability u on u.faculty_id=ts.faculty_id
                  and u.day=ts.day and u.period=ts.period
                  join faculty f on f.id=ts.faculty_id
                  where ts.version_id=?""", (version_id,)):
        out.append(
            f"{r['name']} is marked unavailable on "
            f"{DAYS[r['day']]} P{r['period'] + 1} but is scheduled."
        )

    for r in q("""select distinct r.room_no, c.strength, r.capacity
                  from timetable_sessions ts
                  join classrooms r on r.id=ts.room_id
                  join academic_classes c on c.id=ts.class_id
                  where ts.version_id=? and r.capacity<c.strength""",
               (version_id,)):
        out.append(
            f"Room {r['room_no']} (capacity {r['capacity']}) "
            f"is too small for a class of {r['strength']}."
        )

    for r in q("""select distinct s.name, r.room_no
                  from timetable_sessions ts
                  join subjects s on s.id=ts.subject_id
                  join classrooms r on r.id=ts.room_id
                  where ts.version_id=?
                  and ((s.type='practical' and r.type!='lab')
                  or (s.type='theory' and r.type='lab'))""",
               (version_id,)):
        out.append(
            f"{r['name']} is in the wrong room type ({r['room_no']})."
        )

    return out

def check_placement(version_id, class_id, subject_id, faculty_id, room_id, day, period, exclude_id=0):
    """Return an error message if the placement breaks a rule, else None."""
    c = cfg()
    if not (0 <= day < c["days"] and 0 <= period < c["periods"]):
        return "That slot is outside the working days or periods."

    base = "select 1 from timetable_sessions where version_id=? and day=? and period=? and id!=? and "
    args = (version_id, day, period, exclude_id or 0)

    if one(base + "class_id=?", (*args, class_id)):
        return "This class already has a session in that period."
    if one(base + "faculty_id=?", (*args, faculty_id)):
        return "That faculty member is already teaching in that period."
    if one(base + "room_id=?", (*args, room_id)):
        return "That room is already in use in that period."
    if one("select 1 from unavailability where faculty_id=? and day=? and period=?", (faculty_id, day, period)):
        return "That faculty member is marked unavailable in that period."

    room = one("select * from classrooms where id=?", (room_id,))
    cls = one("select * from academic_classes where id=?", (class_id,))
    sub = one("select * from subjects where id=?", (subject_id,))

    if not (room and cls and sub):
        return "Invalid subject, class, or room."
    if room["capacity"] < cls["strength"]:
        return f"Room {room['room_no']} holds {room['capacity']}, but the class has {cls['strength']} students."
    if (sub["type"] == "practical") != (room["type"] == "lab"):
        return "Practicals need a laboratory and theory sessions need a classroom."

    return None
