import time
from flask import Flask, g, render_template, session
import db
from config import Config
from helpers import DAYS, break_label, cfg, slot_times
from security import check_csrf, csrf_field
from services.notification_service import unread

def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    database = app.config.get("DATABASE", "")

    print("DATABASE_URL_PRESENT:", bool(database))
    print("DATABASE_PREFIX:", repr(database[:15]))
    print(
    "DATABASE_KIND:",
    "postgres" if database.startswith(("postgres://", "postgresql://"))
    else "sqlite_or_missing"
)

    db.init_app(app)

    if app.config.get("BOOTSTRAP"):
        with app.app_context():
            from services.draft_service import bootstrap
            bootstrap()

    from routes import admin, auth, portal, reports, timetable
    for m in (auth, admin, portal, timetable, reports):
        app.register_blueprint(m.bp)

    @app.before_request
    def gate():
        check_csrf()
        g.user = None
        uid = session.get("uid")
        if uid:
            u = db.one("select * from users where id=?", (uid,))
            if u and u["status"] == "active" and u["sv"] == session.get("sv") and session.get("exp", 0) > time.time():
                g.user = u
                if not session.get("remember"):  # sliding idle timeout
                    session["exp"] = time.time() + app.config["IDLE_MINUTES"] * 60
            else:
                session.clear()

    @app.context_processor
    def inject():
        c = cfg()
        return dict(user=g.get("user"), csrf_field=csrf_field, cfg=c, DAYS=DAYS, slots=slot_times(c)[0], brk_label=break_label(c),
                    unread=unread(g.user["id"]) if g.get("user") else 0)

    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(400)
    def err(e):
        return render_template("error.html", code=e.code, msg={403: "You do not have permission to open this page.", 404: "Page not found.",
                                                              400: "The request could not be verified. Go back, refresh, and try again."}[e.code]), e.code

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
