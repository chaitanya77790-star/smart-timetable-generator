import re
import secrets
import time
from functools import wraps
from flask import abort, flash, g, redirect, request, session, url_for
from markupsafe import Markup
from db import now, run

_hits = {}


def blocked(key, n, window):
    t = time.time()
    _hits[key] = [x for x in _hits.get(key, []) if t - x < window]
    return len(_hits[key]) >= n


def hit(key):
    _hits.setdefault(key, []).append(time.time())


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def csrf_field():
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


def check_csrf():
    if request.method == "POST":
        t = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        if not t or not secrets.compare_digest(t, session.get("_csrf", "")):
            abort(400)


def strong(p):
    return len(p) >= 8 and re.search(r"[A-Za-z]", p) and re.search(r"\d", p)


def role(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                flash("Please log in to continue.", "e")
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return f(*a, **k)
        return w
    return deco


def audit(action, uid=None):
    run("insert into audit_logs(user_id,action,ts) values(?,?,?)", (uid or (g.user["id"] if g.get("user") else None), action, now()))
