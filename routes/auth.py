import hashlib
import re
import secrets
import time
from datetime import datetime, timedelta
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from db import now, one, q, run
from security import audit, blocked, hit, role, strong
from services.notification_service import send_email

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
sha = lambda t: hashlib.sha256(t.encode()).hexdigest()


@bp.route("/")
def home():
    return redirect(url_for("portal.dashboard" if g.user else "auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email, pw = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        key = ("login", request.remote_addr, email)
        if blocked(key, 5, 300):
            flash("Too many failed attempts. Please wait a few minutes and try again.", "e")
        elif not EMAIL.match(email) or not pw:
            flash("Enter a valid email address and password.", "e")
        else:
            u = one("select * from users where email=?", (email,))
            if u and u["status"] == "active" and check_password_hash(u["pw"], pw):
                keep = bool(request.form.get("remember"))
                session.clear()
                session.update(uid=u["id"], sv=u["sv"], remember=keep,
                               exp=time.time() + (7 * 86400 if keep else current_app.config["IDLE_MINUTES"] * 60))
                session.permanent = True
                audit("Logged in", u["id"])
                return redirect(url_for("portal.dashboard"))
            hit(key)
            flash("Invalid email or password.", "e")  # same message for unknown, wrong, or disabled accounts
    return render_template("login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        name, email, cid = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("college_id", "").strip()
        r, dept, pw = f.get("role"), f.get("dept_id", type=int), f.get("password", "")
        if r not in ("student", "faculty") or not name or not cid or not EMAIL.match(email):
            flash("Fill in every field with valid values. Admin accounts cannot be self-registered.", "e")
        elif pw != f.get("confirm"):
            flash("The passwords do not match.", "e")
        elif not strong(pw):
            flash("Password needs at least 8 characters, with letters and numbers.", "e")
        elif one("select 1 from users where email=?", (email,)):
            flash("An account with this email already exists.", "e")
        else:
            if r == "student":
                rec = one("""select s.id, c.dept_id from students s join academic_classes c on c.id=s.class_id
                             where s.enrollment=? and s.user_id is null""", (cid,))
                tbl = "students"
            else:
                rec, tbl = one("select id, dept_id from faculty where code=? and user_id is null", (cid,)), "faculty"
            if not rec or rec["dept_id"] != dept:
                flash("No unclaimed record matches that ID and department. Check the ID or contact the administrator.", "e")
            else:
                uid = run("insert into users(name,email,pw,role,created_at) values(?,?,?,?,?)",
                          (name, email, generate_password_hash(pw), r, now()))
                run(f"update {tbl} set user_id=? where id=?", (uid, rec["id"]))
                audit(f"Registered {r} account", uid)
                flash("Account created. You can log in now.", "o")
                return redirect(url_for("auth.login"))
    return render_template("register.html", depts=q("select id, name from departments order by name"))


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        key = ("reset", request.remote_addr)
        if not blocked(key, 5, 900):
            hit(key)
            u = one("select * from users where email=? and status='active'", (email,))
            if u:
                token = secrets.token_urlsafe(32)
                exp = (datetime.now() + timedelta(minutes=current_app.config["RESET_MINUTES"])).isoformat(timespec="seconds")
                run("insert into password_resets(user_id,token_hash,expires_at) values(?,?,?)", (u["id"], sha(token), exp))
                send_email(email, "Reset your Smart Timetable Generator password",
                           f"Open this link within {current_app.config['RESET_MINUTES']} minutes to choose a new password:\n"
                           f"{url_for('auth.reset', token=token, _external=True)}\n\nIf you did not ask for this, ignore this email.")
                audit("Password reset requested", u["id"])
        flash("If that email is registered, a reset link has been sent.", "o")  # generic on purpose
        return redirect(url_for("auth.forgot"))
    return render_template("forgot.html")


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    row = one("select * from password_resets where token_hash=? and used_at is null and expires_at>?", (sha(token), now()))
    if not row:
        flash("This reset link is invalid, expired, or already used.", "e")
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if pw != request.form.get("confirm"):
            flash("The passwords do not match.", "e")
        elif not strong(pw):
            flash("Password needs at least 8 characters, with letters and numbers.", "e")
        else:
            run("update users set pw=?, sv=sv+1 where id=?", (generate_password_hash(pw), row["user_id"]))  # sv+1 signs out other sessions
            run("update password_resets set used_at=? where user_id=? and used_at is null", (now(), row["user_id"]))
            u = one("select email from users where id=?", (row["user_id"],))
            send_email(u["email"], "Your password was changed", "Your Smart Timetable Generator password was just changed. Contact the administrator if this was not you.")
            audit("Password reset completed", row["user_id"])
            flash("Password updated. Please log in.", "o")
            return redirect(url_for("auth.login"))
    return render_template("reset.html", token=token)


@bp.post("/logout")
def logout():
    if g.user:
        audit("Logged out")
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/profile", methods=["GET", "POST"])
@role()
def profile():
    if request.method == "POST":
        f = request.form
        if f.get("action") == "name":
            name = f.get("name", "").strip()
            if name:
                run("update users set name=? where id=?", (name, g.user["id"]))
                flash("Profile updated.", "o")
        else:
            new = f.get("new", "")
            if not check_password_hash(g.user["pw"], f.get("current", "")):
                flash("Current password is incorrect.", "e")
            elif new != f.get("confirm") or not strong(new):
                flash("New passwords must match and have 8+ characters with letters and numbers.", "e")
            else:
                run("update users set pw=?, sv=sv+1 where id=?", (generate_password_hash(new), g.user["id"]))
                session["sv"] = g.user["sv"] + 1  # keep this session signed in
                audit("Password changed")
                flash("Password changed.", "o")
        return redirect(url_for("auth.profile"))
    return render_template("profile.html")
