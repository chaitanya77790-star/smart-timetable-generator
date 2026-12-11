# Smart Timetable Generator

A complete college timetable management system built with **Python (Flask)** and **SQLite for local development**, with **Supabase PostgreSQL support for deployment**.
Theme: Vampire Black `#09080E` and Blaze Orange `#FE6807`. The sidebar is always black; the page area follows the device light or dark setting.

## Run it (Windows)
1. Install Python 3.11 or newer from python.org and enable **Add Python to PATH**.
2. Double-click `run.bat` (or run it from Command Prompt). It creates a local `.venv`, installs dependencies, and starts the app.
3. Open http://127.0.0.1:5000. The first start builds the database and timetable.

Manual setup (Windows/macOS/Linux):
```
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python app.py
```

Run tests after installing dependencies: `python -m pytest -q`. If startup reports `ModuleNotFoundError: flask`, dependencies have not been installed into the Python environment used to launch the app; run `python -m pip install -r requirements.txt` with that same interpreter.

## Your college data (loaded automatically)
The files in `data/` come from the four PDFs you provided:
- `data/students.csv`: 60 students (30 for 2025-26, 30 for 2026-27) in COMP, IT, MECH, AU, and CIVIL
- `data/faculty.csv`: 40 faculty records with temporary passwords; the faculty CSV uses `name,faculty_id,branch,email,password` and has no academic-year column

On the first start the app loads them, creates the accounts, adds sample subjects and rooms, then **generates and publishes a timetable** for the current academic year (2026-27). Delete `timetable.db` to start again from this data.

### Logins
| Role | Email | Password |
|---|---|---|
| Admin | admin@college.edu | Admin@123 |
| Student (example) | aarav.sharma.201@comp.students.college.example | Demo-COMP-201-X7 |
| Faculty (example) | nehakulkarni.comp@faculty.college.example | see `data/faculty.csv` |

Every student uses the email and demo password from `data/students.csv`. Faculty use the email and temporary password from `data/faculty.csv` (the `password` column of their 2026-27 row). Faculty records with the same email share one login. Faculty should change their temporary password under Profile and password after the first login.

### What was assumed (the PDFs do not say)
- Second Year = semester 3 and Third Year = semester 5, division A, 60 students per class (the PDFs list only a few sample students per class).
- COMP, IT, MECH, AU, CIVIL = Computer, Information Technology, Mechanical, Automobile, Civil Engineering.
- Subjects, rooms, and labs are sample data: each 2026-27 class has 4 theory subjects (13 hours) and 1 practical (2 hours), taught by that department's 4 faculty. 8 classrooms and 5 labs.
- Timings: 5 days, 6 periods, starts 09:00, 60-minute lectures, 30-minute break after period 3. Change these under Settings.
- Only the current academic year (Settings) gets a timetable. 2025-26 students and faculty are stored, and their logins work, but they have no sessions.

Sign Up demo: every record in the PDFs already has an account, so first add a new student under Students (for example enrollment `NEW-001`), then use Sign Up with that ID.

**Forgot Password demo:** no email server is needed. The reset link is printed in the terminal where `python app.py` runs (and saved in `outbox.log`).
To send real email, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, and `MAIL_FROM` environment variables.

## What is included
- **Authentication:** login (Remember me, show/hide password, rate limiting, generic errors), sign up linked to college records, forgot and reset password (hashed, single-use, 30-minute tokens), logout, change password, profile, idle session expiry, disabled accounts, audit log.
- **Roles:** Admin (several admins allowed), Faculty, Student. Permissions are checked on the server for every page.
- **College data:** departments, classes (semester and division), students and faculty (both with CSV import and an update option; see `data/sample_students_import.csv` and `data/sample_faculty_import.csv`), faculty weekly limit, subjects (theory or practical), classrooms and labs (capacity), faculty availability, timings and breaks.
- **Generator:** constraint-based scheduling. Hard rules: no faculty, room, or class double-booking; weekly hours met; availability, capacity, and room type respected; practicals in 2 consecutive periods that do not cross the break. Soft preferences: even spread, balanced days, same room for a class. If it cannot finish, it explains why.
- **Versions:** every generation creates a draft. Publish a conflict-free draft to make it live (older versions are archived). Copy any version into a new editable draft.
- **Editor:** click a cell to edit, move, add, or remove a session. Every change is validated before saving.
- **Portals:** Admin dashboard (conflict alerts, activity), Faculty dashboard (today, weekly load), Student dashboard (today, class timetable).
- **Notifications:** in-app messages when a timetable is published, with unread badge.
- **Reports and exports:** faculty workload, room utilization, subject allocation, conflict report, version history. Timetables export to PDF, Excel, CSV, or print.
- **Security:** hashed passwords, CSRF protection on every form, parameterized SQL, secure cookie settings, rate limits, server-side role checks.

## Folder structure
```
app.py            application factory and security gate
config.py         settings (use environment variables in production)
db.py             schema, queries, sample data
security.py       CSRF, rate limiting, role checks, audit
helpers.py        timetable settings, time slots, view scoping
routes/           auth.py, admin.py, portal.py, timetable.py, reports.py
services/         timetable_generator.py, conflict_checker.py,
                  notification_service.py, export_service.py
templates/  static/  tests/
```

## Limits to be aware of
- Department Admin (admin limited to one department) is not built; admins have full access.
- Email verification is replaced by linking sign-up to existing college IDs.
- Practical batches (splitting a division into groups) are not modelled; a practical uses the whole division.
- A manual edit moves one period at a time; the two periods of a practical are not forced to stay together after manual edits.
- For real use set `SECRET_KEY`, `HTTPS=1`, serve behind HTTPS, and change the demo passwords.
- Labs are not tied to a department yet, so a practical can be placed in any free lab (for example a COMP practical in "Auto Lab").

## Put it on GitHub (repo commands)
Create an empty repository on github.com first (no README, no .gitignore), then run in this folder:
```
git init
git add .
git commit -m "Smart Timetable Generator"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/smart-timetable-generator.git
git push -u origin main
```
If Git asks who you are: `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`.
`.gitignore` keeps `timetable.db` out of the repo. Use a private repository, because `data/` holds the demo passwords.

To publish later changes: `git add .`, `git commit -m "message"`, `git push`.
On PythonAnywhere: `git clone https://github.com/YOUR_USERNAME/smart-timetable-generator.git`, and after later pushes run `git pull` in that folder and press Reload on the Web tab.

## CSV import columns
- **Students:** `academic_year,first_name,last_name,email,password,branch,course_year` (the same layout as `data/students.csv`)
- **Faculty:** `name,faculty_id,branch,email,password` (no academic-year field)

Tick **Update existing records** to change people who are already in the system (name, class or department, and password if one is given). Without the tick, existing records are skipped. A password in the file creates or changes that person's login (8+ characters, letters and numbers). Student classes are created automatically when needed.

### Supabase / Vercel deployment
Set `DATABASE_URL` in Vercel to your Supabase PostgreSQL connection URI. The app prefers `DATABASE_URL` and falls back to local SQLite only when it is not set. URL-encode special characters in the database password. Never commit the connection URI or real passwords.

## Running on PostgreSQL (for example on Vercel)
Set the `DATABASE_URL` environment variable to your `postgresql://...` address; without it the app uses the local `timetable.db` (SQLite).
The code works on both. The list pages read rows as plain tuples, because PostgreSQL returns rows as dictionaries, and a failed save is rolled back so later queries keep working.
Also set `SECRET_KEY` and `HTTPS=1`. Vercel has no permanent disk, so a hosted PostgreSQL database is required there.
