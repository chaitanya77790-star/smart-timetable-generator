import csv
import re
import shutil
import sqlite3
import pytest
import security
from app import create_app

ADMIN = ("admin@college.edu", "Admin@123")
FAC = ("nehakulkarni.comp@faculty.college.example", next(r["password"] for r in csv.DictReader(open("data/faculty.csv", newline="", encoding="utf-8")) if r["faculty_id"] == "FAC27COMP01"))
STU = ("aarav.sharma.201@comp.students.college.example", "Demo-COMP-201-X7")


@pytest.fixture(scope="session")
def template_db(tmp_path_factory):
    """Seed the database once (with the college data, no timetable yet) and copy it for every test."""
    path = str(tmp_path_factory.mktemp("db") / "template.db")
    create_app({"TESTING": True, "DATABASE": path, "BOOTSTRAP": False})
    return path


@pytest.fixture
def app(tmp_path, template_db):
    security._hits.clear()
    path = str(tmp_path / "t.db")
    shutil.copy(template_db, path)
    return create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "test", "BOOTSTRAP": False})


@pytest.fixture
def client(app):
    return app.test_client()


def post(c, url, follow_redirects=False, **data):
    with c.session_transaction() as s:
        s.setdefault("_csrf", "tok")
        data["csrf_token"] = s["_csrf"]
    return c.post(url, data=data, follow_redirects=follow_redirects)


def login(c, who):
    return post(c, "/login", email=who[0], password=who[1])


def rows(app, sql, args=()):
    c = sqlite3.connect(app.config["DATABASE"])
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def test_valid_login_opens_dashboard(client):
    assert login(client, ADMIN).status_code == 302
    assert b"Admin dashboard" in client.get("/dashboard").data


def test_invalid_password_denied(client):
    r = post(client, "/login", email=ADMIN[0], password="wrong", follow_redirects=True)
    assert b"Invalid email or password" in r.data and client.get("/dashboard").status_code == 302


def test_login_rate_limited(client):
    for _ in range(5):
        post(client, "/login", email=ADMIN[0], password="bad")
    assert b"Too many failed attempts" in post(client, "/login", email=ADMIN[0], password=ADMIN[1]).data


def test_post_without_csrf_rejected(client):
    assert client.post("/login", data={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 400


def test_duplicate_and_admin_registration_rejected(app, client):
    c = sqlite3.connect(app.config["DATABASE"])
    c.execute("insert into students(name,enrollment,class_id) values('New Student','NEW-001',1)")
    c.commit()
    c.close()
    base = dict(name="X", email="x@college.edu", college_id="NEW-001", dept_id=1, role="student", password="Pass1234", confirm="Pass1234")
    assert post(client, "/register", **base).status_code == 302
    assert b"already exists" in post(client, "/register", **base).data
    assert b"No unclaimed record" in post(client, "/register", **{**base, "email": "y@college.edu"}).data
    assert b"cannot be self-registered" in post(client, "/register", **{**base, "email": "z@college.edu", "role": "admin"}).data


def test_forgot_password_is_generic_and_token_single_use(app, client):
    unknown = post(client, "/forgot", email="nobody@x.com", follow_redirects=True)
    known = post(client, "/forgot", email=STU[0], follow_redirects=True)
    assert b"If that email is registered" in unknown.data and b"If that email is registered" in known.data
    link = re.search(r"/reset/\S+", app.extensions["outbox"][-1][2]).group(0)
    assert post(client, link, password="NewPass123", confirm="NewPass123").status_code == 302
    assert b"invalid, expired, or already used" in client.get(link, follow_redirects=True).data
    assert login(client, (STU[0], "NewPass123")).status_code == 302


def test_expired_reset_link_rejected(app, client):
    post(client, "/forgot", email=STU[0])
    link = re.search(r"/reset/\S+", app.extensions["outbox"][-1][2]).group(0)
    c = sqlite3.connect(app.config["DATABASE"])
    c.execute("update password_resets set expires_at='2000-01-01T00:00:00'")
    c.commit()
    c.close()
    assert b"invalid, expired, or already used" in client.get(link, follow_redirects=True).data


def test_student_cannot_open_admin_pages(client):
    login(client, STU)
    for url in ("/admin/faculty", "/admin/settings", "/timetable/generate", "/reports", "/admin/users"):
        assert client.get(url).status_code == 403
    assert post(client, "/timetable/generate/run").status_code == 403


def test_logout_ends_session(client):
    login(client, ADMIN)
    post(client, "/logout")
    assert client.get("/dashboard").status_code == 302


def generate(client):
    post(client, "/timetable/generate/run")


def test_generated_timetable_has_no_conflicts_and_all_hours(app, client):
    login(client, ADMIN)
    generate(client)
    for col in ("faculty_id", "room_id", "class_id"):
        assert rows(app, f"select count(*) from (select 1 from timetable_sessions group by {col},day,period having count(*)>1)")[0][0] == 0
    need = rows(app, "select sum(weekly_hours) from subjects")[0][0]
    assert rows(app, "select count(*) from timetable_sessions")[0][0] == need


def test_unavailable_faculty_is_respected(app, client):
    login(client, ADMIN)
    c = sqlite3.connect(app.config["DATABASE"])
    for d in range(5):
        for p in range(3):
            c.execute("insert into unavailability values(1,?,?)", (d, p))
    c.commit()
    c.close()
    generate(client)
    assert rows(app, "select count(*) from timetable_sessions where faculty_id=1 and period<3")[0][0] == 0


def test_manual_edit_clash_is_blocked(app, client):
    login(client, ADMIN)
    generate(client)
    s = rows(app, "select id, class_id, subject_id, faculty_id, room_id, day, period from timetable_sessions where class_id=1 limit 1")[0]
    other = rows(app, "select day, period from timetable_sessions where class_id=1 and id!=? limit 1", (s[0],))[0]
    r = post(client, "/timetable/editor/save", version=1, id=s[0], class_id=s[1], subject_id=s[2], faculty_id=s[3], room_id=s[4], day=other[0], period=other[1], follow_redirects=True)
    assert b"Not saved" in r.data
    assert rows(app, "select day, period from timetable_sessions where id=?", (s[0],))[0] == (s[5], s[6])


def test_publish_notifies_and_students_see_timetable(app, client):
    login(client, ADMIN)
    generate(client)
    assert post(client, "/timetable/versions/1/publish").status_code == 302
    assert rows(app, "select status from timetable_versions")[0][0] == "published"
    post(client, "/logout")
    login(client, STU)
    assert b"Version 1" in client.get("/timetable").data
    assert b"published" in client.get("/notifications").data
    assert client.get("/timetable/export/csv").data.startswith(b"Time,Mon")


def test_exports_all_formats(client):
    login(client, ADMIN)
    generate(client)
    assert client.get("/timetable/export/pdf").data[:4] == b"%PDF"
    assert client.get("/timetable/export/xlsx").data[:2] == b"PK"


def test_generator_explains_impossible_setup(client):
    login(client, ADMIN)
    post(client, "/admin/subjects/save", code="X1", name="Extra", class_id=1, type="theory", weekly_hours=30, faculty_id=1)
    assert b"needs" in post(client, "/timetable/generate/run", follow_redirects=True).data


def test_disabled_account_cannot_log_in(app, client):
    login(client, ADMIN)
    uid = rows(app, "select id from users where email=?", (STU[0],))[0][0]
    post(client, f"/admin/users/{uid}/status")
    post(client, "/logout")
    assert b"Invalid email or password" in post(client, "/login", email=STU[0], password=STU[1], follow_redirects=True).data


def test_college_data_is_loaded(app):
    assert rows(app, "select count(*) from departments")[0][0] == 5
    assert rows(app, "select count(*) from students")[0][0] == 60
    assert rows(app, "select count(*) from faculty")[0][0] == 40
    assert rows(app, "select count(*) from users where role='student'")[0][0] == 60
    assert rows(app, "select count(*) from users where role='faculty'")[0][0] == 20   # one login per person


def test_first_start_publishes_a_clash_free_timetable(tmp_path, template_db):
    path = str(tmp_path / "first.db")
    shutil.copy(template_db, path)
    app = create_app({"TESTING": True, "DATABASE": path})          # BOOTSTRAP is on, as in real use
    assert rows(app, "select status from timetable_versions") == [("published",)]
    need = rows(app, "select sum(weekly_hours) from subjects")[0][0]
    assert rows(app, "select count(*) from timetable_sessions")[0][0] == need
    for col in ("faculty_id", "room_id", "class_id"):
        assert rows(app, f"select count(*) from (select 1 from timetable_sessions group by {col},day,period having count(*)>1)")[0][0] == 0


def test_faculty_sees_only_own_timetable(client):
    login(client, ADMIN)
    generate(client)
    post(client, "/timetable/versions/1/publish")
    post(client, "/logout")
    login(client, FAC)
    assert client.get("/timetable").status_code == 200
    assert client.get("/admin/faculty").status_code == 403


def upload(client, url, text, update=False):
    import io
    with client.session_transaction() as s:
        s.setdefault("_csrf", "tok")
        data = {"csrf_token": s["_csrf"], "file": (io.BytesIO(text.encode()), "f.csv")}
    if update:
        data["update"] = "on"
    return client.post(url, data=data, content_type="multipart/form-data", follow_redirects=True)


SH = "academic_year,first_name,last_name,email,password,branch,course_year\n"
FH = "academic_year,name,faculty_id,branch,email,password\n"


def test_student_import_add_skip_and_update(app, client):
    login(client, ADMIN)
    row = "2026-27,New,Learner,new.learner.301@comp.students.college.example,Demo-COMP-301-X7,COMP,Second Year\n"
    assert b"1 added, 0 updated, 0 skipped" in upload(client, "/admin/students/import", SH + row).data
    assert b"1 skipped" in upload(client, "/admin/students/import", SH + row).data          # duplicate is skipped
    changed = row.replace("New,Learner", "Renamed,Learner").replace("Demo-COMP-301-X7", "Changed-Pass-9").replace("COMP,Second", "COMP,Third")
    assert b"0 added, 1 updated" in upload(client, "/admin/students/import", SH + changed, update=True).data
    assert rows(app, "select name from students where enrollment='COMP-301'")[0][0] == "Renamed Learner"
    post(client, "/logout")
    assert login(client, ("new.learner.301@comp.students.college.example", "Changed-Pass-9")).status_code == 302   # new password works
    post(client, "/logout")
    login(client, ADMIN)
    bad = "2026-27,A,B,weak@x.example,abc,COMP,Second Year\n2026-27,A,B,c@x.example,Demo-ZZ-1-X7,NOPE,Second Year\n"
    assert b"2 skipped" in upload(client, "/admin/students/import", SH + bad).data
    assert b"must have these columns" in upload(client, "/admin/students/import", "name,enrollment\nx,y\n").data


def test_faculty_import_add_skip_and_update(app, client):
    login(client, ADMIN)
    row = "2026-27,New Teacher,FAC27COMP05,COMP,nt.comp@faculty.college.example,Demo-FAC27COMP05-X7\n"
    assert b"1 added, 0 updated, 0 skipped" in upload(client, "/admin/faculty/import", FH + row).data
    assert b"1 skipped" in upload(client, "/admin/faculty/import", FH + row).data
    changed = row.replace("New Teacher", "Renamed Teacher").replace("COMP,nt", "IT,nt")
    assert b"0 added, 1 updated" in upload(client, "/admin/faculty/import", FH + changed, update=True).data
    assert rows(app, "select f.name, d.code, f.user_id is not null from faculty f join departments d on d.id=f.dept_id where f.code='FAC27COMP05'")[0] == ("Renamed Teacher", "IT", 1)
    post(client, "/logout")
    assert login(client, ("nt.comp@faculty.college.example", "Demo-FAC27COMP05-X7")).status_code == 302
    post(client, "/logout")
    login(client, ADMIN)
    old = "2025-26,Old Year,FAC26COMP09,COMP,oldyear@faculty.college.example,Demo-FAC26COMP09-X7\n"
    upload(client, "/admin/faculty/import", FH + old)
    assert rows(app, "select user_id from faculty where code='FAC26COMP09'")[0][0] is not None   # every imported faculty row with a password gets a login


def test_faculty_login_uses_the_temporary_password_from_the_data_file(client):
    assert login(client, FAC).status_code == 302
    post(client, "/logout")
    assert b"Invalid email or password" in post(client, "/login", email=FAC[0], password="Demo-FAC27COMP01-X7", follow_redirects=True).data
