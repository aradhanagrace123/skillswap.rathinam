"""SkillSwap - student skill exchange platform for Rathinam College.

Beginner-friendly layout of this file:
  1. Setup & configuration      5. Matching algorithm
  2. Database helpers           6. Routes: skills, explore, matches
  3. Auth helpers               7. Routes: requests, sessions, ratings
  4. Notifications              8. Routes: notifications, reports, admin
"""
import os
import re
import sys
import uuid
from datetime import date, datetime, time, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

import psycopg2
import psycopg2.errors
import psycopg2.extras
from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

# ----------------------------------------------------------------------------
# 1. SETUP & CONFIGURATION
# ----------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")

COLLEGE_DOMAIN = "@rathinam.in"
EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@rathinam\.in$")
CATEGORIES = ["Programming", "Artificial Intelligence", "Data Science", "Graphic Design",
              "Communication", "Languages", "Video Editing", "Photography", "Business",
              "Academic Subjects", "Other"]
LEVELS = ["Beginner", "Intermediate", "Advanced"]
DEPARTMENTS = ["Computer Science", "Information Technology", "Artificial Intelligence & Data Science",
               "Electronics & Communication", "Electrical & Electronics", "Mechanical", "Civil",
               "Biomedical", "Management Studies (MBA)", "Commerce", "Computer Applications (BCA/MCA)",
               "Arts & Science", "Other"]

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY"),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,              # uploads limited to 2 MB
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in (see README).")
csrf = CSRFProtect(app)                              # every POST form needs a CSRF token


def now_local():
    """Current time in the college time zone, without tzinfo (easy to compare with DB dates)."""
    return datetime.now(ZoneInfo(os.environ.get("APP_TIMEZONE", "Asia/Kolkata"))).replace(tzinfo=None)


# ----------------------------------------------------------------------------
# 2. DATABASE HELPERS  (all queries are parameterised: values are never pasted into SQL)
# ----------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = psycopg2.connect(os.environ["DATABASE_URL"], cursor_factory=psycopg2.extras.RealDictCursor)
    return g.db


def query(sql, args=(), one=False):
    cur = get_db().cursor()
    cur.execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=(), returning=False):
    cur = get_db().cursor()
    cur.execute(sql, args)
    row = cur.fetchone() if returning else None
    cur.close()
    return row


@app.teardown_appcontext
def close_db(exc):
    """One request = one transaction: commit if all went well, roll back on any error."""
    db = g.pop("db", None)
    if db is not None:
        db.rollback() if exc else db.commit()
        db.close()


# ----------------------------------------------------------------------------
# 3. AUTH HELPERS
# ----------------------------------------------------------------------------
def current_user():
    if "user" not in g:
        g.user = None
        uid = session.get("user_id")
        if uid:
            user = query("""SELECT s.*, EXISTS (SELECT 1 FROM admin_roles a WHERE a.student_id = s.id) AS is_admin
                            FROM students s WHERE s.id = %s""", (uid,), one=True)
            if user and not user["is_suspended"]:
                g.user = user
            else:
                session.clear()
    return g.user


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user()["is_admin"]:        # checked on the server, every time
            abort(403)
        return view(*args, **kwargs)
    return wrapper


@app.context_processor
def inject_globals():
    user = current_user()
    unread = 0
    if user:
        unread = query("SELECT COUNT(*) AS c FROM notifications WHERE student_id=%s AND NOT is_read",
                       (user["id"],), one=True)["c"]
    return dict(me=user, unread_count=unread, CATEGORIES=CATEGORIES, LEVELS=LEVELS,
                DEPARTMENTS=DEPARTMENTS, today=now_local().date())


@app.template_filter("fdate")
def fdate(d):
    return d.strftime("%a, %d %b %Y") if d else ""


@app.template_filter("ftime")
def ftime(t):
    return t.strftime("%I:%M %p").lstrip("0") if t else ""


@app.template_filter("fdt")
def fdt(d):
    return d.strftime("%d %b %Y, %I:%M %p") if d else ""


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def handle_error(err):
    if "db" in g:
        g.db.rollback()
    messages = {403: "You don't have permission to open this page.",
                404: "We couldn't find that page.",
                413: "That file is too large. Profile pictures must be under 2 MB.",
                500: "Something went wrong on our side. Please try again."}
    code = getattr(err, "code", 500)
    return render_template("error.html", code=code, message=messages.get(code, "Something went wrong.")), code


@app.errorhandler(CSRFError)
def handle_csrf(err):
    flash("Your session expired. Please try that again.", "danger")
    return redirect(request.referrer or url_for("index"))


def save_picture(file):
    """Validate and store an uploaded profile picture. Returns the new file name or None."""
    if not file or not file.filename:
        return None
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in {"png", "jpg", "jpeg", "webp"}:
        raise ValueError("Profile picture must be a PNG, JPG or WEBP image.")
    head = file.read(12)
    file.seek(0)
    looks_ok = (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff")
                or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"))
    if not looks_ok:
        raise ValueError("That file doesn't look like a valid image.")
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{'jpg' if ext == 'jpeg' else ext}"
    file.save(os.path.join(UPLOAD_DIR, name))
    return name


def validate_profile_fields(form):
    errors = []
    if not 2 <= len(form["full_name"]) <= 100:
        errors.append("Full name must be between 2 and 100 characters.")
    if form["department"] not in DEPARTMENTS:
        errors.append("Please choose your department.")
    if form["year_of_study"] not in {"1", "2", "3", "4", "5"}:
        errors.append("Please choose your year of study.")
    return errors


# ----------------------------------------------------------------------------
# 4. NOTIFICATIONS
# ----------------------------------------------------------------------------
def notify(student_id, kind, message, link=None, related_id=None):
    execute("""INSERT INTO notifications (student_id, kind, message, link, related_id)
               VALUES (%s, %s, %s, %s, %s)""", (student_id, kind, message, link, related_id))


# ----------------------------------------------------------------------------
# 5. MATCHING ALGORITHM  (rule-based, NOT artificial intelligence)
# ----------------------------------------------------------------------------
# For you (A) and another student (B):
#   they_teach_me = skills you want to learn  AND  B can teach
#   i_teach_them  = skills B wants to learn   AND  you can teach
#   MUTUAL match  = both lists are non-empty (a true two-way swap)
#   ONE-WAY match = only one list is non-empty
#   coverage_me   = |they_teach_me| / |skills you want to learn|
#   coverage_them = |i_teach_them|  / |skills B wants to learn|
#   score (0-100) = 50 * coverage_me + 50 * coverage_them
# Results are sorted: mutual matches first, then by score (highest first).
def compute_matches(uid):
    mine = query("""SELECT ss.skill_id, ss.skill_type, sk.name FROM student_skills ss
                    JOIN skills sk ON sk.id = ss.skill_id WHERE ss.student_id = %s""", (uid,))
    names = {r["skill_id"]: r["name"] for r in mine}
    my_teach = {r["skill_id"] for r in mine if r["skill_type"] == "teach"}
    my_learn = {r["skill_id"] for r in mine if r["skill_type"] == "learn"}
    if not (my_teach or my_learn):
        return []
    rows = query("""SELECT ss.student_id, ss.skill_id, ss.skill_type, sk.name FROM student_skills ss
                    JOIN skills sk ON sk.id = ss.skill_id JOIN students s ON s.id = ss.student_id
                    WHERE ss.student_id <> %s AND NOT s.is_suspended""", (uid,))
    others = {}
    for r in rows:
        names[r["skill_id"]] = r["name"]
        others.setdefault(r["student_id"], {"teach": set(), "learn": set()})[r["skill_type"]].add(r["skill_id"])

    found = []
    for sid, o in others.items():
        they_teach_me = my_learn & o["teach"]
        i_teach_them = my_teach & o["learn"]
        if not (they_teach_me or i_teach_them):
            continue
        cover_me = len(they_teach_me) / len(my_learn) if my_learn else 0
        cover_them = len(i_teach_them) / len(o["learn"]) if o["learn"] else 0
        mutual = bool(they_teach_me and i_teach_them)
        a = ", ".join(sorted(names[i] for i in they_teach_me))
        b = ", ".join(sorted(names[i] for i in i_teach_them))
        if mutual:
            why = f"You can teach {b}, which they want to learn. They can teach {a}, which you want to learn."
        elif they_teach_me:
            why = f"They can teach {a}, which you want to learn. They aren't looking for anything you teach yet."
        else:
            why = f"They want to learn {b}, which you can teach. They don't teach anything you're looking for yet."
        found.append(dict(student_id=sid, mutual=mutual, score=round(50 * cover_me + 50 * cover_them),
                          explanation=why, they_teach_me_ids=sorted(they_teach_me),
                          i_teach_them_ids=sorted(i_teach_them),
                          they_teach=sorted(names[i] for i in o["teach"]),
                          they_learn=sorted(names[i] for i in o["learn"])))
    if not found:
        return []
    info = {s["id"]: s for s in query(
        "SELECT id, full_name, profile_picture, department, year_of_study FROM students WHERE id = ANY(%s)",
        ([m["student_id"] for m in found],))}
    for m in found:
        m["student"] = info[m["student_id"]]
    found.sort(key=lambda m: (not m["mutual"], -m["score"], m["student"]["full_name"].lower()))
    return found


def notify_new_matches(uid):
    """Tell both students when a new MUTUAL match appears (only once per pair)."""
    me = query("SELECT full_name FROM students WHERE id=%s", (uid,), one=True)
    for m in compute_matches(uid):
        if not m["mutual"]:
            continue
        other = m["student_id"]
        for recipient, partner, partner_name in ((uid, other, m["student"]["full_name"]),
                                                  (other, uid, me["full_name"])):
            seen = query("""SELECT 1 FROM notifications WHERE student_id=%s AND kind='match' AND related_id=%s""",
                         (recipient, partner), one=True)
            if not seen:
                notify(recipient, "match", f"New mutual match: {partner_name} can teach what you want to learn "
                       "and wants to learn what you can teach.", url_for("matches"), partner)


# ----------------------------------------------------------------------------
# PUBLIC PAGES & AUTH ROUTES
# ----------------------------------------------------------------------------
@app.route("/")
def index():
    if current_user():
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("dashboard"))
    form = {}
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("full_name", "email", "department", "year_of_study")}
        form["email"] = form["email"].lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        errors = validate_profile_fields(form)
        if not EMAIL_RE.match(form["email"]):
            errors.append(f"Use your college email address ending in {COLLEGE_DOMAIN}.")
        if not (8 <= len(password) <= 128 and re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
            errors.append("Password must be 8-128 characters and include at least one letter and one number.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if not errors and query("SELECT 1 FROM students WHERE email=%s", (form["email"],), one=True):
            errors.append("An account with this email already exists. Try logging in instead.")
        picture = None
        if not errors:
            try:
                picture = save_picture(request.files.get("profile_picture"))
            except ValueError as e:
                errors.append(str(e))
        if not errors:
            try:
                execute("""INSERT INTO students (full_name, email, password_hash, department, year_of_study, profile_picture)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        (form["full_name"], form["email"], generate_password_hash(password),
                         form["department"], int(form["year_of_study"]), picture))
                get_db().commit()
                flash("Account created! Log in to start swapping skills.", "success")
                return redirect(url_for("login"))
            except psycopg2.errors.UniqueViolation:
                get_db().rollback()
                errors.append("An account with this email already exists. Try logging in instead.")
        for e in errors:
            flash(e, "danger")
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = query("SELECT * FROM students WHERE email=%s", (email,), one=True)
        if not user or not check_password_hash(user["password_hash"], request.form.get("password", "")):
            flash("Incorrect email or password.", "danger")
        elif user["is_suspended"]:
            flash("This account has been suspended. Please contact the SkillSwap administrator.", "danger")
        else:
            session.clear()                          # new session on login (prevents session fixation)
            session["user_id"] = user["id"]
            session.permanent = True
            flash(f"Welcome back, {user['full_name'].split()[0]}!", "success")
            return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# ----------------------------------------------------------------------------
# DASHBOARD
# ----------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    me = current_user()
    counts = query("""SELECT COUNT(*) FILTER (WHERE skill_type='teach') AS teach,
                             COUNT(*) FILTER (WHERE skill_type='learn') AS learn
                      FROM student_skills WHERE student_id=%s""", (me["id"],), one=True)
    matches = compute_matches(me["id"])
    pending = fetch_requests("er.receiver_id = %s AND er.status = 'pending'", (me["id"],))
    upcoming = [s for s in fetch_sessions(me["id"]) if s["status"] == "scheduled"
                and datetime.combine(s["session_date"], s["session_time"]) >= now_local()][:4]
    notes = query("SELECT * FROM notifications WHERE student_id=%s ORDER BY created_at DESC LIMIT 5", (me["id"],))
    activity = fetch_requests("er.requester_id = %s OR er.receiver_id = %s", (me["id"], me["id"]), limit=5,
                              order="er.updated_at DESC")
    return render_template("dashboard.html", counts=counts, matches=matches[:3], match_total=len(matches),
                           pending=pending, upcoming=upcoming, notes=notes, activity=activity)


# ----------------------------------------------------------------------------
# PROFILES
# ----------------------------------------------------------------------------
@app.route("/profile")
@app.route("/profile/<int:student_id>")
@login_required
def profile(student_id=None):
    me = current_user()
    student_id = student_id or me["id"]
    student = query("SELECT * FROM students WHERE id=%s", (student_id,), one=True)
    if not student or (student["is_suspended"] and not me["is_admin"]):
        abort(404)
    skills = query("""SELECT ss.*, sk.name, sk.category FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                      WHERE ss.student_id=%s ORDER BY ss.created_at DESC""", (student_id,))
    stats = query("""SELECT (SELECT COUNT(*) FROM exchange_requests WHERE status='completed'
                              AND (requester_id=%s OR receiver_id=%s)) AS completed,
                            (SELECT ROUND(AVG(rating),1) FROM ratings WHERE ratee_id=%s) AS avg_rating,
                            (SELECT COUNT(*) FROM ratings WHERE ratee_id=%s) AS rating_count""",
                  (student_id,) * 4, one=True)
    received = query("""SELECT r.*, s.full_name AS rater_name, s.id AS rater_id FROM ratings r
                        JOIN students s ON s.id=r.rater_id WHERE r.ratee_id=%s ORDER BY r.created_at DESC""", (student_id,))
    given = []
    if student_id == me["id"]:
        given = query("""SELECT r.*, s.full_name AS ratee_name FROM ratings r JOIN students s ON s.id=r.ratee_id
                         WHERE r.rater_id=%s ORDER BY r.created_at DESC""", (student_id,))
    return render_template("profile.html", student=student, skills=skills, stats=stats,
                           received=received, given=given, is_own=(student_id == me["id"]))


@app.route("/profile/edit", methods=["GET", "POST"])
@login_required
def edit_profile():
    me = current_user()
    if request.method == "POST":
        form = {k: request.form.get(k, "").strip() for k in ("full_name", "department", "year_of_study", "bio", "interests")}
        errors = validate_profile_fields(form)
        if len(form["bio"]) > 500:
            errors.append("Introduction must be 500 characters or fewer.")
        if len(form["interests"]) > 300:
            errors.append("Learning interests must be 300 characters or fewer.")
        picture = me["profile_picture"]
        if not errors:
            try:
                new_pic = save_picture(request.files.get("profile_picture"))
                picture = new_pic or picture
                if request.form.get("remove_picture") and not new_pic:
                    picture = None
            except ValueError as e:
                errors.append(str(e))
        if not errors:
            execute("""UPDATE students SET full_name=%s, department=%s, year_of_study=%s, bio=%s, interests=%s,
                       profile_picture=%s WHERE id=%s""",
                    (form["full_name"], form["department"], int(form["year_of_study"]), form["bio"],
                     form["interests"], picture, me["id"]))
            flash("Profile updated.", "success")
            return redirect(url_for("profile"))
        for e in errors:
            flash(e, "danger")
        me = {**me, **form}
    return render_template("edit_profile.html", student=me)


# ----------------------------------------------------------------------------
# 6. SKILLS, EXPLORE, MATCHES
# ----------------------------------------------------------------------------
def clean_skill_form(form):
    name = " ".join(form.get("name", "").split())
    if name.islower() or name.isupper():              # "python" / "PYTHON" -> "Python" (keeps names tidy)
        name = name.title()
    data = dict(name=name, category=form.get("category", ""),
                level=form.get("level", ""), skill_type=form.get("skill_type", ""),
                description=form.get("description", "").strip())
    errors = []
    if not 2 <= len(data["name"]) <= 60:
        errors.append("Skill name must be between 2 and 60 characters.")
    if data["category"] not in CATEGORIES:
        errors.append("Please choose a category.")
    if data["level"] not in LEVELS:
        errors.append("Please choose a skill level.")
    if data["skill_type"] not in ("teach", "learn"):
        errors.append("Please choose whether you can teach this or want to learn it.")
    if len(data["description"]) > 500:
        errors.append("Description must be 500 characters or fewer.")
    return data, errors


def get_or_create_skill(name, category):
    row = query("SELECT id FROM skills WHERE lower(name)=lower(%s)", (name,), one=True)
    if row:
        return row["id"]
    return execute("INSERT INTO skills (name, category) VALUES (%s,%s) RETURNING id", (name, category), returning=True)["id"]


@app.route("/skills/add", methods=["GET", "POST"])
@login_required
def add_skill():
    me = current_user()
    data = {"skill_type": request.args.get("type", "teach")}
    if request.method == "POST":
        data, errors = clean_skill_form(request.form)
        if not errors:
            skill_id = get_or_create_skill(data["name"], data["category"])
            opposite = "learn" if data["skill_type"] == "teach" else "teach"
            if query("SELECT 1 FROM student_skills WHERE student_id=%s AND skill_id=%s AND skill_type=%s",
                     (me["id"], skill_id, opposite), one=True):
                errors.append("You already listed this skill on the other side. You can't teach and learn the same skill.")
            elif query("SELECT 1 FROM student_skills WHERE student_id=%s AND skill_id=%s AND skill_type=%s",
                       (me["id"], skill_id, data["skill_type"]), one=True):
                errors.append("You have already added this skill.")
            else:
                execute("""INSERT INTO student_skills (student_id, skill_id, skill_type, level, description)
                           VALUES (%s,%s,%s,%s,%s)""",
                        (me["id"], skill_id, data["skill_type"], data["level"], data["description"]))
                notify_new_matches(me["id"])
                flash("Skill added.", "success")
                return redirect(url_for("profile"))
        for e in errors:
            flash(e, "danger")
    return render_template("add_skill.html", item=data, editing=False)


def own_listing_or_404(listing_id):
    row = query("""SELECT ss.*, sk.name, sk.category FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                   WHERE ss.id=%s AND ss.student_id=%s""", (listing_id, current_user()["id"]), one=True)
    if not row:
        abort(404)                                    # also hides other students' listings
    return row


@app.route("/skills/<int:listing_id>/edit", methods=["GET", "POST"])
@login_required
def edit_skill(listing_id):
    item = own_listing_or_404(listing_id)
    if request.method == "POST":
        data, errors = clean_skill_form({**request.form.to_dict(), "skill_type": item["skill_type"]})
        # the type can't be changed when editing; delete and re-add instead
        if not errors:
            skill_id = get_or_create_skill(data["name"], data["category"])
            clash = query("""SELECT 1 FROM student_skills WHERE student_id=%s AND skill_id=%s AND id<>%s""",
                          (item["student_id"], skill_id, listing_id), one=True)
            if clash:
                errors.append("You already have a listing for this skill.")
            else:
                execute("""UPDATE student_skills SET skill_id=%s, level=%s, description=%s, updated_at=NOW()
                           WHERE id=%s""", (skill_id, data["level"], data["description"], listing_id))
                notify_new_matches(item["student_id"])
                flash("Skill updated.", "success")
                return redirect(url_for("profile"))
        for e in errors:
            flash(e, "danger")
        item = {**item, **data}
    return render_template("add_skill.html", item=item, editing=True)


@app.route("/skills/<int:listing_id>/delete", methods=["POST"])
@login_required
def delete_skill(listing_id):
    own_listing_or_404(listing_id)
    execute("DELETE FROM student_skills WHERE id=%s", (listing_id,))
    flash("Skill removed.", "success")
    return redirect(url_for("profile"))


@app.route("/explore")
@login_required
def explore():
    me = current_user()
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    level = request.args.get("level", "")
    stype = request.args.get("type", "teach")
    if stype not in ("teach", "learn", "all"):
        stype = "teach"
    sql = """SELECT ss.id, ss.skill_id, ss.skill_type, ss.level, ss.description, sk.name AS skill_name, sk.category,
                    s.id AS student_id, s.full_name, s.profile_picture, s.department, s.year_of_study
             FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id JOIN students s ON s.id=ss.student_id
             WHERE NOT s.is_suspended AND s.id <> %s"""
    args = [me["id"]]
    if q:
        sql += " AND sk.name ILIKE %s"
        args.append(f"%{q}%")
    if category in CATEGORIES:
        sql += " AND sk.category = %s"
        args.append(category)
    if level in LEVELS:
        sql += " AND ss.level = %s"
        args.append(level)
    if stype != "all":
        sql += " AND ss.skill_type = %s"
        args.append(stype)
    sql += " ORDER BY ss.created_at DESC LIMIT 60"
    results = query(sql, args)
    my_learn = {r["skill_id"] for r in query(
        "SELECT skill_id FROM student_skills WHERE student_id=%s AND skill_type='learn'", (me["id"],))}
    for r in results:
        r["fits_goal"] = r["skill_type"] == "teach" and r["skill_id"] in my_learn
    results.sort(key=lambda r: not r["fits_goal"])    # stable: goal-matching listings float to the top
    return render_template("explore.html", results=results, q=q, category=category, level=level, stype=stype)


@app.route("/matches")
@login_required
def matches():
    all_matches = compute_matches(current_user()["id"])
    only = request.args.get("show", "all")
    shown = [m for m in all_matches if m["mutual"]] if only == "mutual" else all_matches
    return render_template("matches.html", matches=shown, mutual_count=sum(m["mutual"] for m in all_matches),
                           total=len(all_matches), only=only)


# ----------------------------------------------------------------------------
# 7. EXCHANGE REQUESTS, SESSIONS, RATINGS
# ----------------------------------------------------------------------------
def fetch_requests(where, args, limit=None, order="er.created_at DESC"):
    sql = f"""SELECT er.*, rq.full_name AS requester_name, rq.profile_picture AS requester_pic,
                     rc.full_name AS receiver_name, rc.profile_picture AS receiver_pic,
                     ws.name AS wanted_name, os.name AS offered_name,
                     (SELECT r.rating FROM ratings r WHERE r.exchange_id=er.id AND r.rater_id=%s) AS my_rating
              FROM exchange_requests er
              JOIN students rq ON rq.id=er.requester_id JOIN students rc ON rc.id=er.receiver_id
              JOIN skills ws ON ws.id=er.wanted_skill_id JOIN skills os ON os.id=er.offered_skill_id
              WHERE {where} ORDER BY {order}"""
    if limit:
        sql += f" LIMIT {int(limit)}"
    return query(sql, (current_user()["id"],) + tuple(args))


def exchange_for_participant(exchange_id):
    ex = query("SELECT * FROM exchange_requests WHERE id=%s", (exchange_id,), one=True)
    me = current_user()
    if not ex or me["id"] not in (ex["requester_id"], ex["receiver_id"]):
        abort(404)
    ex["other_id"] = ex["receiver_id"] if ex["requester_id"] == me["id"] else ex["requester_id"]
    return ex


@app.route("/requests")
@login_required
def requests_page():
    me = current_user()
    sent = fetch_requests("er.requester_id = %s", (me["id"],))
    received = fetch_requests("er.receiver_id = %s", (me["id"],))
    return render_template("requests.html", sent=sent, received=received, tab=request.args.get("tab", "received"))


@app.route("/requests/new/<int:receiver_id>", methods=["GET", "POST"])
@login_required
def new_request(receiver_id):
    me = current_user()
    receiver = query("SELECT * FROM students WHERE id=%s AND NOT is_suspended", (receiver_id,), one=True)
    if not receiver or receiver_id == me["id"]:
        abort(404)
    theirs = query("""SELECT sk.id, sk.name, ss.level FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                      WHERE ss.student_id=%s AND ss.skill_type='teach' ORDER BY sk.name""", (receiver_id,))
    mine = query("""SELECT sk.id, sk.name, ss.level FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                    WHERE ss.student_id=%s AND ss.skill_type='teach' ORDER BY sk.name""", (me["id"],))
    if not theirs:
        flash(f"{receiver['full_name']} hasn't listed any skills to teach yet.", "info")
        return redirect(url_for("profile", student_id=receiver_id))
    if not mine:
        flash("Add at least one skill you can teach first. An exchange needs something to offer in return.", "info")
        return redirect(url_for("add_skill", type="teach"))
    if request.method == "POST":
        chosen = dict(wanted=request.form.get("wanted_skill_id", type=int),
                      offered=request.form.get("offered_skill_id", type=int), message=request.form.get("message", ""))
    else:                                              # links from Explore/Matches pre-select the skills
        chosen = dict(wanted=request.args.get("wanted", type=int), offered=request.args.get("offered", type=int), message="")
    if request.method == "POST":
        wanted, offered = chosen["wanted"], chosen["offered"]
        message = chosen["message"].strip()
        errors = []
        if wanted not in {s["id"] for s in theirs}:
            errors.append(f"Choose a skill that {receiver['full_name']} can teach.")
        if offered not in {s["id"] for s in mine}:
            errors.append("Choose one of the skills you can teach.")
        if len(message) > 500:
            errors.append("Message must be 500 characters or fewer.")
        if not errors and query("""SELECT 1 FROM exchange_requests WHERE requester_id=%s AND receiver_id=%s
                                   AND wanted_skill_id=%s AND offered_skill_id=%s
                                   AND status IN ('pending','accepted')""",
                                (me["id"], receiver_id, wanted, offered), one=True):
            errors.append("You already have an active request for this exact exchange.")
        if not errors:
            try:
                req = execute("""INSERT INTO exchange_requests (requester_id, receiver_id, wanted_skill_id, offered_skill_id, message)
                                 VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                              (me["id"], receiver_id, wanted, offered, message), returning=True)
                notify(receiver_id, "request", f"{me['full_name']} sent you an exchange request.",
                       url_for("requests_page", tab="received"), req["id"])
                flash("Exchange request sent.", "success")
                return redirect(url_for("requests_page", tab="sent"))
            except psycopg2.errors.UniqueViolation:
                get_db().rollback()
                errors.append("You already have an active request for this exact exchange.")
        for e in errors:
            flash(e, "danger")
    return render_template("request_form.html", receiver=receiver, theirs=theirs, mine=mine, chosen=chosen)


def change_status(exchange_id, allowed_from, new_status, who):
    """Shared logic for accept / reject / cancel / complete. `who` is 'receiver', 'requester' or 'either'."""
    me = current_user()
    ex = exchange_for_participant(exchange_id)
    role_ok = (who == "either" or (who == "receiver" and ex["receiver_id"] == me["id"])
               or (who == "requester" and ex["requester_id"] == me["id"]))
    if not role_ok:
        abort(403)
    if ex["status"] not in allowed_from:
        flash(f"This request is already {ex['status']}, so that action isn't available.", "danger")
        return None
    execute("UPDATE exchange_requests SET status=%s, updated_at=NOW() WHERE id=%s", (new_status, exchange_id))
    return ex


@app.route("/requests/<int:exchange_id>/accept", methods=["POST"])
@login_required
def accept_request(exchange_id):
    ex = change_status(exchange_id, ("pending",), "accepted", "receiver")
    if ex:
        notify(ex["requester_id"], "request", f"{current_user()['full_name']} accepted your exchange request. "
               "You can now schedule a session.", url_for("sessions_page"), exchange_id)
        flash("Request accepted. Schedule your first session from the Sessions page.", "success")
    return redirect(url_for("requests_page", tab="received"))


@app.route("/requests/<int:exchange_id>/reject", methods=["POST"])
@login_required
def reject_request(exchange_id):
    ex = change_status(exchange_id, ("pending",), "rejected", "receiver")
    if ex:
        notify(ex["requester_id"], "request", f"{current_user()['full_name']} declined your exchange request.",
               url_for("requests_page", tab="sent"), exchange_id)
        flash("Request rejected.", "info")
    return redirect(url_for("requests_page", tab="received"))


@app.route("/requests/<int:exchange_id>/cancel", methods=["POST"])
@login_required
def cancel_request(exchange_id):
    ex = change_status(exchange_id, ("pending",), "cancelled", "requester")
    if ex:
        notify(ex["receiver_id"], "request", f"{current_user()['full_name']} cancelled their exchange request.",
               url_for("requests_page", tab="received"), exchange_id)
        flash("Request cancelled.", "info")
    return redirect(url_for("requests_page", tab="sent"))


@app.route("/requests/<int:exchange_id>/complete", methods=["POST"])
@login_required
def complete_request(exchange_id):
    ex = change_status(exchange_id, ("accepted",), "completed", "either")
    if ex:
        execute("""UPDATE learning_sessions SET status='cancelled', updated_at=NOW()
                   WHERE exchange_id=%s AND status='scheduled' AND session_date > %s""",
                (exchange_id, now_local().date()))
        notify(ex["other_id"], "request", f"{current_user()['full_name']} marked your exchange as completed. "
               "Leave a rating and feedback!", url_for("requests_page", tab="received"), exchange_id)
        flash("Exchange completed. Please rate your partner below.", "success")
    return redirect(url_for("requests_page", tab="sent" if ex and ex["requester_id"] == current_user()["id"] else "received"))


@app.route("/exchanges/<int:exchange_id>/rate", methods=["POST"])
@login_required
def rate_exchange(exchange_id):
    me = current_user()
    ex = exchange_for_participant(exchange_id)
    back = redirect(url_for("requests_page", tab="sent" if ex["requester_id"] == me["id"] else "received"))
    rating = request.form.get("rating", type=int)
    feedback = request.form.get("feedback", "").strip()
    if ex["status"] != "completed":
        flash("You can only rate an exchange after it is completed.", "danger")
    elif rating is None or not 1 <= rating <= 5:
        flash("Choose a rating from 1 to 5 stars.", "danger")
    elif len(feedback) > 500:
        flash("Feedback must be 500 characters or fewer.", "danger")
    elif query("SELECT 1 FROM ratings WHERE exchange_id=%s AND rater_id=%s", (exchange_id, me["id"]), one=True):
        flash("You have already rated this exchange.", "danger")
    else:
        try:
            execute("INSERT INTO ratings (exchange_id, rater_id, ratee_id, rating, feedback) VALUES (%s,%s,%s,%s,%s)",
                    (exchange_id, me["id"], ex["other_id"], rating, feedback))
            notify(ex["other_id"], "rating", f"{me['full_name']} rated your exchange {rating}/5.",
                   url_for("profile"), exchange_id)
            flash("Thanks! Your rating was saved.", "success")
        except psycopg2.errors.UniqueViolation:
            get_db().rollback()
            flash("You have already rated this exchange.", "danger")
    return back


# ---- learning sessions ------------------------------------------------------
def fetch_sessions(uid):
    return query("""SELECT ls.*, er.requester_id, er.receiver_id, p.id AS partner_id, p.full_name AS partner_name,
                           ws.name AS wanted_name, os.name AS offered_name
                    FROM learning_sessions ls JOIN exchange_requests er ON er.id=ls.exchange_id
                    JOIN students p ON p.id = CASE WHEN er.requester_id=%s THEN er.receiver_id ELSE er.requester_id END
                    JOIN skills ws ON ws.id=er.wanted_skill_id JOIN skills os ON os.id=er.offered_skill_id
                    WHERE er.requester_id=%s OR er.receiver_id=%s
                    ORDER BY ls.session_date, ls.session_time""", (uid, uid, uid))


def parse_session_form(form):
    errors, d, t = [], None, None
    try:
        d = date.fromisoformat(form.get("session_date", ""))
    except ValueError:
        errors.append("Choose a valid session date.")
    try:
        t = time.fromisoformat(form.get("session_time", ""))
    except ValueError:
        errors.append("Choose a valid session time.")
    desc = form.get("description", "").strip()
    if not 3 <= len(desc) <= 300:
        errors.append("Describe what you'll cover in 3-300 characters.")
    if d and t:
        now = now_local()
        if datetime.combine(d, t) <= now:
            errors.append("The session must be in the future.")
        elif d > now.date() + timedelta(days=180):
            errors.append("Sessions can be scheduled up to 6 months ahead.")
    return d, t, desc, errors


@app.route("/sessions")
@login_required
def sessions_page():
    me = current_user()
    now = now_local()
    all_sessions = fetch_sessions(me["id"])
    upcoming = [s for s in all_sessions if s["status"] == "scheduled"
                and datetime.combine(s["session_date"], s["session_time"]) >= now]
    other = [s for s in reversed(all_sessions) if s not in upcoming]
    schedulable = fetch_requests("(er.requester_id = %s OR er.receiver_id = %s) AND er.status = 'accepted'",
                                 (me["id"], me["id"]))
    return render_template("sessions.html", upcoming=upcoming, other=other, schedulable=schedulable,
                           open_exchange=request.args.get("exchange", type=int))


@app.route("/sessions/new/<int:exchange_id>", methods=["POST"])
@login_required
def new_session(exchange_id):
    me = current_user()
    ex = exchange_for_participant(exchange_id)
    d, t, desc, errors = parse_session_form(request.form)
    if ex["status"] != "accepted":
        errors.append("Sessions can only be scheduled for accepted exchanges.")
    if errors:
        for e in errors:
            flash(e, "danger")
        return redirect(url_for("sessions_page", exchange=exchange_id))
    execute("""INSERT INTO learning_sessions (exchange_id, proposed_by, session_date, session_time, description)
               VALUES (%s,%s,%s,%s,%s)""", (exchange_id, me["id"], d, t, desc))
    notify(ex["other_id"], "session", f"{me['full_name']} scheduled a session on {fdate(d)} at {ftime(t)}.",
           url_for("sessions_page"), exchange_id)
    flash("Session scheduled.", "success")
    return redirect(url_for("sessions_page"))


def session_for_participant(session_id):
    s = query("""SELECT ls.*, er.requester_id, er.receiver_id, er.status AS exchange_status
                 FROM learning_sessions ls JOIN exchange_requests er ON er.id=ls.exchange_id WHERE ls.id=%s""",
              (session_id,), one=True)
    me = current_user()
    if not s or me["id"] not in (s["requester_id"], s["receiver_id"]):
        abort(404)
    s["other_id"] = s["receiver_id"] if s["requester_id"] == me["id"] else s["requester_id"]
    return s


@app.route("/sessions/<int:session_id>/reschedule", methods=["POST"])
@login_required
def reschedule_session(session_id):
    me = current_user()
    s = session_for_participant(session_id)
    d, t, desc, errors = parse_session_form(request.form)
    if s["status"] != "scheduled":
        errors.append("Only scheduled sessions can be rescheduled.")
    if errors:
        for e in errors:
            flash(e, "danger")
    else:
        execute("""UPDATE learning_sessions SET session_date=%s, session_time=%s, description=%s, updated_at=NOW()
                   WHERE id=%s""", (d, t, desc, session_id))
        notify(s["other_id"], "session", f"{me['full_name']} rescheduled your session to {fdate(d)} at {ftime(t)}.",
               url_for("sessions_page"), s["exchange_id"])
        flash("Session rescheduled.", "success")
    return redirect(url_for("sessions_page"))


@app.route("/sessions/<int:session_id>/cancel", methods=["POST"])
@login_required
def cancel_session(session_id):
    me = current_user()
    s = session_for_participant(session_id)
    if s["status"] != "scheduled":
        flash("Only scheduled sessions can be cancelled.", "danger")
    else:
        execute("UPDATE learning_sessions SET status='cancelled', updated_at=NOW() WHERE id=%s", (session_id,))
        notify(s["other_id"], "session", f"{me['full_name']} cancelled the session planned for {fdate(s['session_date'])}.",
               url_for("sessions_page"), s["exchange_id"])
        flash("Session cancelled.", "info")
    return redirect(url_for("sessions_page"))


@app.route("/sessions/<int:session_id>/complete", methods=["POST"])
@login_required
def complete_session(session_id):
    me = current_user()
    s = session_for_participant(session_id)
    if s["status"] != "scheduled":
        flash("Only scheduled sessions can be marked completed.", "danger")
    elif s["session_date"] > now_local().date():
        flash("You can mark a session completed on or after its date.", "danger")
    else:
        execute("UPDATE learning_sessions SET status='completed', updated_at=NOW() WHERE id=%s", (session_id,))
        notify(s["other_id"], "session", f"{me['full_name']} marked your session as completed.",
               url_for("sessions_page"), s["exchange_id"])
        flash("Session marked completed. When you're done with the whole exchange, mark it completed on the Requests page.", "success")
    return redirect(url_for("sessions_page"))


# ----------------------------------------------------------------------------
# 8. NOTIFICATIONS, REPORTS, ADMIN
# ----------------------------------------------------------------------------
@app.route("/notifications")
@login_required
def notifications():
    items = query("SELECT * FROM notifications WHERE student_id=%s ORDER BY created_at DESC LIMIT 100",
                  (current_user()["id"],))
    return render_template("notifications.html", items=items)


@app.route("/notifications/<int:note_id>/read", methods=["POST"])
@login_required
def mark_read(note_id):
    n = query("SELECT * FROM notifications WHERE id=%s AND student_id=%s", (note_id, current_user()["id"]), one=True)
    if not n:
        abort(404)
    execute("UPDATE notifications SET is_read=TRUE WHERE id=%s", (note_id,))
    if request.form.get("go") and n["link"] and n["link"].startswith("/"):
        return redirect(n["link"])
    return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_read():
    execute("UPDATE notifications SET is_read=TRUE WHERE student_id=%s AND NOT is_read", (current_user()["id"],))
    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications"))


@app.route("/report", methods=["POST"])
@login_required
def report():
    me = current_user()
    student_id = request.form.get("student_id", type=int)
    listing_id = request.form.get("listing_id", type=int)
    reason = request.form.get("reason", "").strip()
    target = query("""SELECT ss.id, ss.student_id, sk.name FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                      WHERE ss.id=%s""", (listing_id,), one=True) if listing_id else None
    if target:
        student_id = target["student_id"]
    if not student_id or student_id == me["id"] or not query("SELECT 1 FROM students WHERE id=%s", (student_id,), one=True):
        abort(404)
    if not 10 <= len(reason) <= 500:
        flash("Please explain the problem in 10-500 characters.", "danger")
    elif query("""SELECT 1 FROM reports WHERE reporter_id=%s AND reported_student_id=%s AND status='open'
                  AND reported_listing_id IS NOT DISTINCT FROM %s""", (me["id"], student_id, listing_id if target else None), one=True):
        flash("You have already reported this. An admin will review it.", "info")
    else:
        execute("""INSERT INTO reports (reporter_id, reported_student_id, reported_listing_id, listing_label, reason)
                   VALUES (%s,%s,%s,%s,%s)""",
                (me["id"], student_id, listing_id if target else None, target["name"] if target else None, reason))
        flash("Report sent to the SkillSwap admins. Thank you for keeping the community safe.", "success")
    return redirect(request.referrer or url_for("explore"))


@app.route("/admin")
@admin_required
def admin():
    q = request.args.get("q", "").strip()
    stats = query("""SELECT (SELECT COUNT(*) FROM students) AS students,
                            (SELECT COUNT(*) FROM students WHERE is_suspended) AS suspended,
                            (SELECT COUNT(*) FROM students WHERE created_at > NOW() - INTERVAL '7 days') AS new_week,
                            (SELECT COUNT(*) FROM student_skills) AS listings,
                            (SELECT COUNT(*) FROM skills) AS skills,
                            (SELECT COUNT(*) FROM exchange_requests) AS requests,
                            (SELECT COUNT(*) FROM exchange_requests WHERE status='pending') AS pending,
                            (SELECT COUNT(*) FROM exchange_requests WHERE status='completed') AS completed,
                            (SELECT COUNT(*) FROM learning_sessions) AS sessions,
                            (SELECT COUNT(*) FROM reports WHERE status='open') AS open_reports,
                            (SELECT ROUND(AVG(rating),2) FROM ratings) AS avg_rating""", one=True)
    students = query("""SELECT s.*, EXISTS (SELECT 1 FROM admin_roles a WHERE a.student_id=s.id) AS is_admin,
                               (SELECT COUNT(*) FROM student_skills ss WHERE ss.student_id=s.id) AS skill_count
                        FROM students s WHERE (%s = '' OR s.full_name ILIKE %s OR s.email ILIKE %s)
                        ORDER BY s.created_at DESC LIMIT 100""", (q, f"%{q}%", f"%{q}%"))
    listings = query("""SELECT ss.id, ss.skill_type, ss.level, ss.created_at, sk.name, sk.category,
                               s.full_name, s.id AS student_id FROM student_skills ss
                        JOIN skills sk ON sk.id=ss.skill_id JOIN students s ON s.id=ss.student_id
                        ORDER BY ss.created_at DESC LIMIT 50""")
    reports = query("""SELECT r.*, rp.full_name AS reporter_name, st.full_name AS student_name
                       FROM reports r JOIN students rp ON rp.id=r.reporter_id JOIN students st ON st.id=r.reported_student_id
                       ORDER BY (r.status='open') DESC, r.created_at DESC LIMIT 50""")
    exchanges = query("""SELECT er.*, rq.full_name AS requester_name, rc.full_name AS receiver_name,
                                ws.name AS wanted_name, os.name AS offered_name
                         FROM exchange_requests er JOIN students rq ON rq.id=er.requester_id
                         JOIN students rc ON rc.id=er.receiver_id JOIN skills ws ON ws.id=er.wanted_skill_id
                         JOIN skills os ON os.id=er.offered_skill_id ORDER BY er.updated_at DESC LIMIT 30""")
    return render_template("admin.html", stats=stats, students=students, listings=listings,
                           reports=reports, exchanges=exchanges, q=q)


@app.route("/admin/listings/<int:listing_id>/remove", methods=["POST"])
@admin_required
def admin_remove_listing(listing_id):
    row = query("""SELECT ss.student_id, sk.name FROM student_skills ss JOIN skills sk ON sk.id=ss.skill_id
                   WHERE ss.id=%s""", (listing_id,), one=True)
    if not row:
        abort(404)
    execute("DELETE FROM student_skills WHERE id=%s", (listing_id,))
    notify(row["student_id"], "admin", f"Your listing \"{row['name']}\" was removed by an administrator for "
           "breaking community guidelines.", url_for("profile"))
    flash("Listing removed.", "success")
    return redirect(url_for("admin") + "#listings")


@app.route("/admin/students/<int:student_id>/<action>", methods=["POST"])
@admin_required
def admin_student_action(student_id, action):
    if action not in ("suspend", "restore"):
        abort(404)
    target = query("""SELECT s.id, EXISTS (SELECT 1 FROM admin_roles a WHERE a.student_id=s.id) AS is_admin
                      FROM students s WHERE s.id=%s""", (student_id,), one=True)
    if not target:
        abort(404)
    if target["is_admin"] or student_id == current_user()["id"]:
        flash("Admin accounts can't be suspended.", "danger")
    else:
        execute("UPDATE students SET is_suspended=%s WHERE id=%s", (action == "suspend", student_id))
        flash("Account suspended." if action == "suspend" else "Account restored.", "success")
    return redirect(url_for("admin") + "#students")


@app.route("/admin/reports/<int:report_id>/resolve", methods=["POST"])
@admin_required
def admin_resolve_report(report_id):
    execute("UPDATE reports SET status='resolved', resolved_at=NOW() WHERE id=%s", (report_id,))
    flash("Report marked as resolved.", "success")
    return redirect(url_for("admin") + "#reports")


# ----------------------------------------------------------------------------
# COMMAND-LINE HELPERS:  flask --app app init-db   |   flask --app app make-admin you@rathinam.in
# ----------------------------------------------------------------------------
@app.cli.command("init-db")
def init_db_command():
    """Create all tables from schema.sql."""
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        conn = psycopg2.connect(os.environ["DATABASE_URL"])
        with conn, conn.cursor() as cur:
            cur.execute(f.read())
        conn.close()
    print("Database tables are ready.")


@app.cli.command("make-admin")
@__import__("click").argument("email")
def make_admin_command(email):
    """Give an existing student account admin rights."""
    conn = psycopg2.connect(os.environ["DATABASE_URL"])
    with conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM students WHERE email=%s", (email.strip().lower(),))
        row = cur.fetchone()
        if not row:
            sys.exit("No student with that email. Register on the website first, then run this again.")
        cur.execute("INSERT INTO admin_roles (student_id) VALUES (%s) ON CONFLICT DO NOTHING", (row[0],))
    conn.close()
    print(f"{email} is now an admin.")


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_ENV") != "production", port=int(os.environ.get("PORT", 5000)))
