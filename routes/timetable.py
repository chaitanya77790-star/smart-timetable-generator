from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for
from db import now, one, q, run
from helpers import cells, cfg, entities, scope
from security import audit, role
from services import export_service as ex
from services.conflict_checker import check_placement, find_conflicts
from services.notification_service import notify_everyone
from services.draft_service import create_draft

bp = Blueprint("timetable", __name__, url_prefix="/timetable")


@bp.route("")
@role()
def view():
    v, e, ver = scope()
    admin = g.user["role"] == "admin"
    grid = cells(ver["id"], v, e) if ver and e else {}
    return render_template("timetable.html", v=v, e=e, ver=ver, grid=grid, items=entities(v) if admin else [],
                           versions=q("select * from timetable_versions order by number desc") if admin else [])


@bp.route("/export/<fmt>")
@role()
def export(fmt):
    v, e, ver = scope()
    if fmt not in ("csv", "xlsx", "pdf") or not ver or not e:
        abort(404)
    label = dict(entities(v)).get(e, "timetable")
    rows, title = ex.rows_for(cfg(), cells(ver["id"], v, e), v), f"{label} timetable (version {ver['number']})"
    data, mime = {"csv": (ex.to_csv(rows), "text/csv"), "xlsx": (ex.to_xlsx(rows, title), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                  "pdf": (ex.to_pdf(rows, title), "application/pdf")}[fmt]
    audit(f"Exported {label} as {fmt}")
    return Response(data, mimetype=mime, headers={"Content-Disposition": f"attachment; filename=timetable.{fmt}"})


@bp.route("/generate")
@role("admin")
def generator():
    return render_template("generate.html", versions=q("""select v.*, u.name by_name, (select count(*) from timetable_sessions where version_id=v.id) n
                                                           from timetable_versions v left join users u on u.id=v.created_by order by v.number desc"""))


@bp.post("/generate/run")
@role("admin")
def run_generate():
    vid, num, msgs, probs = create_draft(g.user["id"])
    if probs:
        for p in probs:
            flash(p, "e")
        return redirect(url_for("timetable.generator"))
    audit(f"Generated draft version {num}")
    if msgs:
        for m in msgs:
            flash(m, "e")
        flash(f"Draft {num} was created but is incomplete. Fix the causes above, or complete it in the editor.", "e")
    else:
        flash(f"Draft version {num} generated with no conflicts. Review it, then publish.", "o")
    return redirect(url_for("timetable.generator"))


@bp.post("/versions/<int:vid>/<action>")
@role("admin")
def version_action(vid, action):
    ver = one("select * from timetable_versions where id=?", (vid,)) or abort(404)
    back = redirect(url_for("timetable.generator"))
    if action == "publish":
        bad = find_conflicts(vid)
        if ver["status"] != "draft" or bad:
            flash("Only a conflict-free draft can be published." + (" " + bad[0] if bad else ""), "e")
            return back
        run("update timetable_versions set status='archived' where status='published'")
        run("update timetable_versions set status='published' where id=?", (vid,))
        notify_everyone(f"Timetable version {ver['number']} has been published.")
        audit(f"Published version {ver['number']}")
        flash("Published. Students and faculty were notified.", "o")
    elif action == "delete":
        if ver["status"] == "published":
            flash("A published version cannot be deleted.", "e")
        else:
            run("delete from timetable_sessions where version_id=?", (vid,))
            run("delete from timetable_versions where id=?", (vid,))
            audit(f"Deleted version {ver['number']}")
            flash("Version deleted.", "o")
    elif action == "copy":
        num = one("select max(number) m from timetable_versions")["m"] + 1
        nid = run("insert into timetable_versions(number,status,created_by,created_at,note) values(?,?,?,?,?)", (num, "draft", g.user["id"], now(), f"Copy of version {ver['number']}"))
        run("insert into timetable_sessions(version_id,class_id,subject_id,faculty_id,room_id,day,period) select ?,class_id,subject_id,faculty_id,room_id,day,period from timetable_sessions where version_id=?", (nid, vid))
        audit(f"Copied version {ver['number']} to draft {num}")
        flash(f"Draft {num} created. You can edit it.", "o")
        return redirect(url_for("timetable.editor", version=nid))
    else:
        abort(404)
    return back


@bp.route("/editor")
@role("admin")
def editor():
    ver = one("select * from timetable_versions where id=?", (request.args.get("version", type=int),)) or one("select * from timetable_versions order by number desc limit 1")
    if not ver:
        flash("Generate a timetable first.", "e")
        return redirect(url_for("timetable.generator"))
    items = entities("c")
    e = request.args.get("e", type=int)
    e = e if e in [i for i, _ in items] else (items[0][0] if items else None)
    subs = q("select id, name, code from subjects where class_id=? order by name", (e,))
    return render_template("editor.html", ver=ver, e=e, items=items, grid=cells(ver["id"], "c", e), subs=subs, fac=entities("f"), rooms=q("select id, room_no, type, capacity from classrooms order by room_no"),
                           versions=q("select * from timetable_versions order by number desc"), conflicts=find_conflicts(ver["id"]))


def _draft(vid):
    ver = one("select * from timetable_versions where id=?", (vid,))
    if not ver or ver["status"] != "draft":
        abort(400)
    return ver


@bp.post("/editor/save")
@role("admin")
def editor_save():
    f = request.form
    vid, cid, sid, fid, rid, day, per, sess = (f.get(k, type=int) for k in ("version", "class_id", "subject_id", "faculty_id", "room_id", "day", "period", "id"))
    _draft(vid)
    back = redirect(url_for("timetable.editor", version=vid, e=cid))
    if None in (cid, sid, fid, rid, day, per):
        flash("Fill in every field.", "e")
        return back
    if not one("select 1 from subjects where id=? and class_id=?", (sid, cid)):
        flash("That subject does not belong to this class.", "e")
        return back
    err = check_placement(vid, cid, sid, fid, rid, day, per, sess)
    if err:
        flash("Not saved: " + err, "e")
        return back
    if sess:
        run("update timetable_sessions set subject_id=?, faculty_id=?, room_id=?, day=?, period=? where id=? and version_id=?", (sid, fid, rid, day, per, sess, vid))
    else:
        run("insert into timetable_sessions(version_id,class_id,subject_id,faculty_id,room_id,day,period) values(?,?,?,?,?,?,?)", (vid, cid, sid, fid, rid, day, per))
    audit(f"Edited draft {vid}")
    flash("Session saved.", "o")
    return back


@bp.post("/editor/delete")
@role("admin")
def editor_delete():
    vid, sess, cid = (request.form.get(k, type=int) for k in ("version", "id", "class_id"))
    _draft(vid)
    run("delete from timetable_sessions where id=? and version_id=?", (sess, vid))
    audit(f"Removed a session from draft {vid}")
    flash("Session removed.", "o")
    return redirect(url_for("timetable.editor", version=vid, e=cid))
