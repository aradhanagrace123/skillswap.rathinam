# SkillSwap – Student Skill Exchange Platform

SkillSwap lets **Rathinam College** students teach what they know and learn what they want from each other, for free.
Example: Student A teaches Python and wants Graphic Design; Student B teaches Graphic Design and wants Python.
SkillSwap spots this as a **mutual match**.

Built with **Python + Flask**, **PostgreSQL** (psycopg2), HTML/CSS/JavaScript. No paid templates, no watermarks.

---

## 1. What's inside

```
SkillSwap/
├── app.py              ← the whole Flask backend (routes, matching, validation) – read top to bottom
├── schema.sql          ← PostgreSQL tables, constraints and indexes
├── requirements.txt    ← Python packages
├── .env.example        ← copy to .env and fill in (secrets live here, never in code)
├── Procfile            ← production start command (gunicorn)
├── tests_workflow.py   ← automated end-to-end test of every major workflow
├── templates/          ← HTML pages (Jinja2); base.html is the shared layout
└── static/             ← style.css, script.js, uploads/ (profile pictures)
```

Features: college-only registration (backend-enforced `@rathinam.in`), login/logout, profiles, add/edit/delete skills,
Explore with search + filters, automatic matching, exchange requests, session scheduling, in-app notifications,
ratings & feedback, reports, admin dashboard (suspend accounts, remove listings), student dashboard.

## 2. How matching works (it is rule-based, **not AI**)

For you and another student:

* `they_teach_me` = skills you want to learn **and** they can teach
* `i_teach_them`  = skills they want to learn **and** you can teach
* **Mutual match** = both lists are non-empty. **One-way match** = only one is non-empty.
* `score = 50 × (they_teach_me ÷ everything you want to learn) + 50 × (i_teach_them ÷ everything they want to learn)`
* Sorted: mutual matches first, then highest score. You never match with yourself; suspended students are skipped.

The code is the function `compute_matches()` in `app.py`. Skill names are compared case-insensitively
(`python` = `Python`), because every skill is stored once in the `skills` table.

## 3. Run it locally on macOS

You need Python 3.10+ and PostgreSQL.

```bash
# 1. Install tools (Homebrew: https://brew.sh)
brew install python postgresql@16
brew services start postgresql@16

# 2. Create the database and a database user (change the password!)
psql postgres -c "CREATE USER skillswap_user WITH PASSWORD 'choose_a_password';"
psql postgres -c "CREATE DATABASE skillswap OWNER skillswap_user;"

# 3. Get the code, then create a virtual environment and install packages
cd SkillSwap
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Configure secrets
cp .env.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"   # copy the output into SECRET_KEY in .env
# edit .env: set DATABASE_URL=postgresql://skillswap_user:choose_a_password@localhost:5432/skillswap

# 5. Create the tables
flask --app app init-db          # (or: psql "$DATABASE_URL" -f schema.sql)

# 6. Start the site
python app.py                    # open http://127.0.0.1:5000
```

### Make yourself an admin
Register normally on the website, then run:
```bash
flask --app app make-admin yourname@rathinam.in
```
An **Admin** link appears in the menu. Admin rights are stored in the `admin_roles` table and checked on the server for every admin URL.

## 4. Run the tests

The test script **wipes the database it points to**, so use a separate one:
```bash
psql postgres -c "CREATE DATABASE skillswap_test OWNER skillswap_user;"
export TEST_DATABASE_URL=postgresql://skillswap_user:choose_a_password@localhost:5432/skillswap_test
python tests_workflow.py
```
It covers registration rules, login/logout, skills, explore, matching, requests, sessions, notifications,
ratings, reports and admin permissions (120 checks). Expected last line: `120 passed, 0 failed`.

## 5. Upload to GitHub

```bash
cd SkillSwap
git init
git add .
git status            # check that ".env" is NOT listed (.gitignore already excludes it)
git commit -m "SkillSwap first version"
# create an empty repository on github.com first, then:
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/skillswap.git
git push -u origin main
```
Never commit `.env`. If you ever do, change your SECRET_KEY and database password immediately.

## 6. Deploy on Render

1. On [render.com](https://render.com) create a **PostgreSQL** database (name `skillswap`). Copy its **Internal Database URL** and **External Database URL**.
2. Create the tables once, from your Mac, using the **External** URL:
   `psql "EXTERNAL_DATABASE_URL" -f schema.sql`
3. Create a **Web Service** from your GitHub repo:
   * Runtime: **Python 3**
   * Build command: `pip install -r requirements.txt`
   * Start command: `gunicorn app:app --workers 2`
4. Add **Environment Variables**:
   * `SECRET_KEY` = a long random value (generate as above)
   * `DATABASE_URL` = the **Internal** Database URL
   * `FLASK_ENV` = `production` (turns on secure cookies, so the site must be opened via https, which Render provides)
   * `APP_TIMEZONE` = `Asia/Kolkata`
   * `PYTHON_VERSION` = `3.12.3` (optional, pins Python)
5. Deploy, register on the live site, then make an admin using the Render **Shell** tab:
   `flask --app app make-admin yourname@rathinam.in`

**Important notes for Render**
* Profile pictures are saved in `static/uploads/`. On Render's free tier the disk is wiped on each deploy, so uploaded pictures disappear
  (students then see their initial instead). For a permanent fix add a Render Disk mounted at `static/uploads`, or move uploads to cloud storage.
* Free web services sleep when idle, so the first page load can take ~30–60 seconds.
* This project was tested locally (PostgreSQL 16, Flask test client + gunicorn smoke test). It has **not** been deployed to Render by the author of this file;
  follow the steps above and check the Render logs if anything differs.

## 7. Security summary

| Area | What SkillSwap does |
|---|---|
| Passwords | Hashed with Werkzeug (scrypt + salt); never stored in plain text |
| College-only | `@rathinam.in` checked by a strict regex **on the server**, plus a CHECK constraint in the database |
| SQL injection | Every query is parameterised (`%s` placeholders) |
| CSRF | Flask-WTF protects every POST form |
| Sessions | HttpOnly, SameSite=Lax, Secure in production, 8-hour lifetime, session reset on login |
| Authorisation | Login required on all app pages; students can only edit/delete their own skills; request/session/rating actions check that you are a participant; admin pages check `admin_roles` |
| Uploads | Extension whitelist + file-signature check, 2 MB limit, random file names |
| Secrets | `SECRET_KEY` and `DATABASE_URL` come from environment variables (`.env` is git-ignored) |
| Transactions | Each web request runs in one database transaction: it commits only if everything succeeded |

Not included (ideas for later): email verification, password reset by email, login rate limiting, cloud image storage.
Because there is no email verification, anyone who types a valid-looking `@rathinam.in` address can register; mention this honestly in your evaluation.

## 8. Database tables

`students`, `admin_roles`, `skills`, `student_skills` (teach/learn listings), `exchange_requests`, `learning_sessions`,
`notifications`, `ratings`, `reports`. A partial unique index (`uq_requests_active`) stops duplicate pending/accepted requests;
`UNIQUE (exchange_id, rater_id)` stops duplicate ratings.

## 9. Explaining it in your evaluation

* **Request flow:** pending → accepted / rejected / cancelled (by sender) → completed (either student) → both can rate.
* **Sessions** can only be created for *accepted* exchanges; dates must be in the future (checked on the server).
* **Why a `skills` table?** So "python" and "Python" are one skill and can be matched.
* **Where is the logic?** Matching: `compute_matches()`. Request rules: `change_status()` and `new_request()`. Admin: `admin_required` decorator.

## 10. Troubleshooting

* `SECRET_KEY is not set` → you forgot to create `.env`.
* `could not connect to server` → PostgreSQL isn't running (`brew services start postgresql@16`) or `DATABASE_URL` is wrong.
* `relation "students" does not exist` → run `flask --app app init-db`.
* Icons/fonts missing → the pages load Google Fonts and Bootstrap Icons from a CDN; you need internet access. The site still works without them.
