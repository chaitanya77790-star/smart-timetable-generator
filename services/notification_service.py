import smtplib
from email.message import EmailMessage
from flask import current_app
from db import now, one, q, run


def notify(user_ids, message):
    for uid in user_ids:
        run("insert into notifications(user_id,message,created_at) values(?,?,?)", (uid, message, now()))


def notify_everyone(message):
    notify([r["id"] for r in q("select id from users where status='active' and role!='admin'")], message)


def unread(uid):
    return one("select count(*) c from notifications where user_id=? and read_at is null", (uid,))["c"]


def send_email(to, subject, body):
    """Sends through SMTP when configured; otherwise prints to the terminal and writes outbox.log (development)."""
    c = current_app.config
    current_app.extensions.setdefault("outbox", []).append((to, subject, body))
    if c.get("SMTP_HOST"):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = c["MAIL_FROM"], to, subject
        m.set_content(body)
        with smtplib.SMTP(c["SMTP_HOST"], c["SMTP_PORT"]) as s:
            s.starttls()
            if c.get("SMTP_USER"):
                s.login(c["SMTP_USER"], c["SMTP_PASS"])
            s.send_message(m)
    elif not c.get("TESTING"):
        print(f"\n--- EMAIL (development) ---\nTo: {to}\nSubject: {subject}\n{body}\n---------------------------\n")
        with open("outbox.log", "a", encoding="utf-8") as f:
            f.write(f"{now()} | {to} | {subject}\n{body}\n\n")
