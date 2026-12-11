import os
from datetime import timedelta

BASE = os.path.dirname(os.path.abspath(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")
    DATABASE = (
    os.environ.get("DATABASE_URL")
    or os.environ.get("DATABASE")
    or os.path.join(BASE, "timetable.db")
).strip().strip('"').strip("'")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("HTTPS") == "1"  # set HTTPS=1 in production
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    IDLE_MINUTES = 30      # session expiry for users without "Remember me"
    RESET_MINUTES = 30     # password reset link lifetime
    BOOTSTRAP = True  # build and publish a timetable on the very first start
    SMTP_HOST = os.environ.get("SMTP_HOST")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USER = os.environ.get("SMTP_USER")
    SMTP_PASS = os.environ.get("SMTP_PASS")
    MAIL_FROM = os.environ.get("MAIL_FROM", "timetable@college.local")
