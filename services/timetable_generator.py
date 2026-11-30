"""Constraint-based timetable generator (randomized greedy search with retries)."""
import random
from collections import Counter

WHY = {"class": "the class timetable has no free slot left",
       "faculty": "faculty availability or load is too tight",
       "room": "no suitable free room or lab with enough capacity"}


def validate(c, classes, subjects, faculty, rooms):
    """Pre-checks. Returns a list of problems (empty if generation can start)."""
    probs, slots = [], c["days"] * c["periods"]
    for cl in classes:
        tot = sum(s["weekly_hours"] for s in subjects if s["class_id"] == cl["id"])
        if tot > slots:
            probs.append(f"{cl['label']} needs {tot} periods per week but only {slots} exist.")
        if not any(r["type"] == "classroom" and r["capacity"] >= cl["strength"] for r in rooms):
            probs.append(f"No classroom can hold {cl['label']} ({cl['strength']} students).")
        if any(s["type"] == "practical" for s in subjects if s["class_id"] == cl["id"]) and not any(
                r["type"] == "lab" and r["capacity"] >= cl["strength"] for r in rooms):
            probs.append(f"No laboratory can hold {cl['label']} for practicals.")
    load = Counter()
    for s in subjects:
        load[s["faculty_id"]] += s["weekly_hours"]
    for f in faculty:
        if load[f["id"]] > f["max_load"]:
            probs.append(f"{f['name']} is assigned {load[f['id']]} hours but the weekly limit is {f['max_load']}.")
    if not subjects:
        probs.append("No subjects have been added.")
    return probs


def generate(c, classes, subjects, rooms, unavail, tries=300):
    """Return (sessions, messages). Each session: class_id, subject_id, faculty_id, room_id, day, period."""
    D, P, B = c["days"], c["periods"], c["brk"]
    cls = {x["id"]: x for x in classes}
    best, best_left = [], None
    for _ in range(tries):
        occ, out, left, pref, units = set(), [], [], {}, []
        for s in subjects:
            n = s["weekly_hours"]
            if s["type"] == "practical":
                units += [(s, 2)] * (n // 2) + ([(s, 1)] if n % 2 else [])
            else:
                units += [(s, 1)] * n
        random.shuffle(units)
        units.sort(key=lambda u: -u[1])
        for s, ln in units:
            want = "lab" if s["type"] == "practical" else "classroom"
            strength = cls[s["class_id"]]["strength"]
            pick, bs, why = None, 1e9, Counter()
            for d in range(D):
                same = sum(1 for x in out if x["class_id"] == s["class_id"] and x["day"] == d and x["subject_id"] == s["id"])
                fl = sum(1 for x in out if x["faculty_id"] == s["faculty_id"] and x["day"] == d)
                cl = sum(1 for x in out if x["class_id"] == s["class_id"] and x["day"] == d)
                for p in range(P - ln + 1):
                    if ln > 1 and B and p < B < p + ln:
                        continue
                    ps = range(p, p + ln)
                    if any(("c", s["class_id"], d, k) in occ for k in ps):
                        why["class"] += 1
                        continue
                    if any(("f", s["faculty_id"], d, k) in occ or (s["faculty_id"], d, k) in unavail for k in ps):
                        why["faculty"] += 1
                        continue
                    free = [r for r in rooms if r["type"] == want and r["capacity"] >= strength
                            and all(("r", r["id"], d, k) not in occ for k in ps)]
                    if not free:
                        why["room"] += 1
                        continue
                    sc = same * 20 + fl * 2 + cl * 2 + random.random() * 3
                    if sc < bs:
                        free.sort(key=lambda r: (r["id"] != pref.get(s["class_id"]), r["capacity"], random.random()))
                        bs, pick = sc, (d, p, free[0]["id"])
            if not pick:
                left.append((s, ln, why.most_common(1)[0][0] if why else "class"))
                continue
            d, p, r = pick
            if want == "classroom":
                pref.setdefault(s["class_id"], r)
            for k in range(p, p + ln):
                out.append({"class_id": s["class_id"], "subject_id": s["id"], "faculty_id": s["faculty_id"], "room_id": r, "day": d, "period": k})
                occ.update({("c", s["class_id"], d, k), ("f", s["faculty_id"], d, k), ("r", r, d, k)})
        if best_left is None or sum(x[1] for x in left) < sum(x[1] for x in best_left):
            best, best_left = out, left
        if not left:
            break
    msgs = [f"{s['name']} ({cls[s['class_id']]['label']}): {ln} period(s) not placed because {WHY[w]}." for s, ln, w in best_left]
    return best, msgs
