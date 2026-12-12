"""End-to-end workflow test. Run:  python tests_workflow.py   (uses a throw-away database named in TEST_DATABASE_URL)
WARNING: this DELETES all data in that database. Never point it at real data."""
import os, re, sys, io
from datetime import timedelta
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
import psycopg2
import app as skill
skill.app.config["WTF_CSRF_ENABLED"] = True

conn = psycopg2.connect(os.environ["DATABASE_URL"]); conn.autocommit = True
cur = conn.cursor()
cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
cur.execute(open("schema.sql").read())

passed = failed = 0
def check(name, cond, extra=""):
    global passed, failed
    if cond: passed += 1; print(f"  PASS  {name}")
    else: failed += 1; print(f"  FAIL  {name} {extra}")

class Browser:
    def __init__(self): self.c = skill.app.test_client()
    def token(self, path="/login"):
        html = self.c.get(path).get_data(as_text=True)
        m = re.search(r'name="csrf_token" value="([^"]+)"', html)
        return m.group(1) if m else ""
    def get(self, path): return self.c.get(path, follow_redirects=True)
    def post(self, path, data=None, page="/dashboard", **kw):
        data = dict(data or {}); data["csrf_token"] = self.token(page)
        return self.c.post(path, data=data, follow_redirects=True, **kw)

def register(b, name, email, pw="Passw0rd1", dept="Computer Science", year="2", **kw):
    return b.post("/register", dict(full_name=name, email=email, password=pw, confirm_password=pw,
                                    department=dept, year_of_study=year, **kw), page="/register")
def login(b, email, pw="Passw0rd1"): return b.post("/login", dict(email=email, password=pw), page="/login")
def txt(r): return r.get_data(as_text=True)

print("1-2. Registration rules")
a, bb, c = Browser(), Browser(), Browser()
r = register(a, "Asha Kumar", "asha@gmail.com"); check("rejects non-college email", "ending in @rathinam.in" in txt(r))
r = register(a, "Asha Kumar", "asha@rathinam.in.evil.com"); check("rejects lookalike domain", "ending in @rathinam.in" in txt(r))
r = register(a, "Asha Kumar", "asha@rathinam.in", pw="short"); check("rejects weak password", "at least one letter and one number" in txt(r))
r = a.post("/register", dict(full_name="Asha Kumar", email="asha@rathinam.in", password="Passw0rd1", confirm_password="Different1", department="Computer Science", year_of_study="2"), page="/register")
check("rejects mismatched passwords", "do not match" in txt(r))
r = register(a, "Asha Kumar", "ASHA@rathinam.in"); check("registers valid email (case-insensitive)", "Account created" in txt(r))
r = register(a, "Asha Again", "asha@rathinam.in"); check("blocks duplicate email", "already exists" in txt(r))
cur.execute("SELECT password_hash FROM students WHERE email='asha@rathinam.in'"); h = cur.fetchone()[0]
check("password is hashed, not plain text", "Passw0rd1" not in h and len(h) > 40)
register(bb, "Bala Raj", "bala@rathinam.in", dept="Information Technology", year="3")
register(c, "Charu S", "charu@rathinam.in", year="1")

print("3. Login / logout / protection")
check("dashboard blocked when logged out", "Log in" in txt(Browser().get("/dashboard")) and "Please log in" in txt(Browser().get("/dashboard")))
r = login(a, "asha@rathinam.in", "wrongpass1"); check("wrong password rejected", "Incorrect email or password" in txt(r))
r = login(a, "asha@rathinam.in"); check("login works", "Welcome back, Asha" in txt(r))
login(bb, "bala@rathinam.in"); login(c, "charu@rathinam.in")
r = a.post("/logout", page="/dashboard"); check("logout works", "logged out" in txt(r))
check("session cleared after logout", "Please log in" in txt(a.get("/dashboard")))
login(a, "asha@rathinam.in")
r = a.c.post("/skills/add", data=dict(name="X"), follow_redirects=True); check("POST without CSRF token is rejected", "session expired" in txt(r) or "Log in" in txt(r))

print("4. Skills")
def add(b, name, cat, level, stype, desc=""):
    return b.post("/skills/add", dict(name=name, category=cat, level=level, skill_type=stype, description=desc), page="/skills/add")
r = add(a, "Python", "Programming", "Advanced", "teach", "Loops to Flask"); check("add teach skill", "Skill added" in txt(r))
r = add(a, "graphic design", "Graphic Design", "Beginner", "learn"); check("add learn skill", "Skill added" in txt(r))
r = add(a, "PYTHON", "Programming", "Advanced", "teach"); check("duplicate skill blocked", "already added" in txt(r))
r = add(a, "Python", "Programming", "Advanced", "learn"); check("cannot teach and learn same skill", "teach and learn the same skill" in txt(r))
r = add(a, "", "Nope", "Expert", "x"); check("skill validation messages", "Skill name must be" in txt(r) and "choose a category" in txt(r))
cur.execute("SELECT ss.id FROM student_skills ss JOIN skills s ON s.id=ss.skill_id WHERE s.name='Python'"); py_listing = cur.fetchone()[0]
r = a.post(f"/skills/{py_listing}/edit", dict(name="Python", category="Programming", level="Intermediate", description="Updated"), page=f"/skills/{py_listing}/edit")
check("edit skill", "Skill updated" in txt(r) and "Updated" in txt(r))
r = bb.post(f"/skills/{py_listing}/edit", dict(name="Hacked", category="Other", level="Beginner"), page="/skills/add"); check("cannot edit another student's skill", r.status_code == 404)
r = bb.post(f"/skills/{py_listing}/delete", page="/skills/add"); check("cannot delete another student's skill", r.status_code == 404)
add(a, "Chess", "Other", "Beginner", "teach"); cur.execute("SELECT ss.id FROM student_skills ss JOIN skills s ON s.id=ss.skill_id WHERE s.name='Chess'"); cid = cur.fetchone()[0]
r = a.post(f"/skills/{cid}/delete", page="/profile"); check("delete own skill", "Skill removed" in txt(r))
add(bb, "Graphic Design", "Graphic Design", "Advanced", "teach", "Logos and posters")
add(bb, "Python", "Programming", "Beginner", "learn")
add(c, "Python", "Programming", "Beginner", "teach")
add(c, "Public Speaking", "Communication", "Beginner", "learn"); add(a, "Public Speaking", "Communication", "Intermediate", "teach")
cur.execute("SELECT COUNT(*) FROM skills WHERE lower(name)='python'"); check("skill names are shared case-insensitively", cur.fetchone()[0] == 1)

print("5. Explore")
r = txt(a.get("/explore?q=graphic")); check("search finds Bala's Graphic Design", "Bala Raj" in r and "Matches your learning goal" in r)
r = txt(a.get("/explore?q=python")); check("own listings excluded", "Asha Kumar" not in r and "Charu S" in r)
check("category filter", "Bala Raj" in txt(a.get("/explore?category=Graphic+Design")) and "Charu S" not in txt(a.get("/explore?category=Graphic+Design")))
check("level filter", "Charu S" in txt(a.get("/explore?level=Beginner")))
check("empty state shown", "No skills found" in txt(a.get("/explore?q=zzzzqq")))
check("'wants to learn' filter", "Wants to learn" in txt(a.get("/explore?type=learn")))

print("6. Matching + 10. match notifications")
ms = skill.compute_matches  # run inside app context
with skill.app.app_context():
    cur.execute("SELECT id FROM students WHERE email='asha@rathinam.in'"); aid = cur.fetchone()[0]
    cur.execute("SELECT id FROM students WHERE email='bala@rathinam.in'"); bid = cur.fetchone()[0]
    cur.execute("SELECT id FROM students WHERE email='charu@rathinam.in'"); cid_ = cur.fetchone()[0]
    res = ms(aid)
check("mutual match found first", res and res[0]["student_id"] == bid and res[0]["mutual"])
check("score formula: Asha<->Bala = 100", res[0]["score"] == 100, str(res[0]["score"]))
check("one-way match listed after mutual", len(res) == 2 and res[1]["student_id"] == cid_ and not res[1]["mutual"])
check("one-way score = 50", res[1]["score"] == 50, str(res[1]["score"]))
check("self excluded", all(m["student_id"] != aid for m in res))
r = txt(a.get("/matches")); check("matches page shows explanation", "Mutual match" in r and "which they want to learn" in r)
check("mutual-only tab", "Charu S" not in txt(a.get("/matches?show=mutual")))
cur.execute("SELECT COUNT(*) FROM notifications WHERE kind='match' AND student_id IN (%s,%s)", (aid, bid)); check("both students notified of new mutual match (once each)", cur.fetchone()[0] == 2)

print("7. Exchange requests")
cur.execute("SELECT id FROM skills WHERE name='Graphic Design'"); gd = cur.fetchone()[0]
cur.execute("SELECT id FROM skills WHERE name='Python'"); py = cur.fetchone()[0]
r = a.post(f"/requests/new/{bid}", dict(wanted_skill_id=gd, offered_skill_id=py, message="Let's swap!"), page=f"/requests/new/{bid}"); check("send request", "Exchange request sent" in txt(r))
r = a.post(f"/requests/new/{bid}", dict(wanted_skill_id=gd, offered_skill_id=py), page=f"/requests/new/{bid}"); check("duplicate active request blocked", "already have an active request" in txt(r))
r = a.post(f"/requests/new/{bid}", dict(wanted_skill_id=py, offered_skill_id=py), page=f"/requests/new/{bid}"); check("must pick a skill the receiver teaches", "can teach" in txt(r))
check("cannot request yourself", a.get(f"/requests/new/{aid}").status_code == 404)
check("receiver notified", "sent you an exchange request" in txt(bb.get("/notifications")))
check("receiver sees request", "Asha Kumar" in txt(bb.get("/requests?tab=received")))
cur.execute("SELECT id FROM exchange_requests"); rid = cur.fetchone()[0]
r = a.post(f"/requests/{rid}/accept", page="/requests"); check("requester cannot accept own request", r.status_code == 403)
r = c.post(f"/requests/{rid}/cancel", page="/requests"); check("outsider cannot touch request", r.status_code == 404)
r = bb.post(f"/requests/{rid}/accept", page="/requests"); check("receiver accepts", "Request accepted" in txt(r))
check("requester notified of acceptance", "accepted your exchange request" in txt(a.get("/notifications")))
r = a.post(f"/requests/{rid}/cancel", page="/requests"); check("cannot cancel once accepted", "already accepted" in txt(r))
# reject / cancel flows with Charu
cur.execute("SELECT id FROM skills WHERE name='Python'")
r = a.post(f"/requests/new/{cid_}", dict(wanted_skill_id=py, offered_skill_id=py, message=""), page=f"/requests/new/{cid_}"); check("send 2nd request (to Charu)", "Exchange request sent" in txt(r))
cur.execute("SELECT id FROM exchange_requests WHERE receiver_id=%s", (cid_,)); rid2 = cur.fetchone()[0]
r = a.post(f"/requests/{rid2}/cancel", page="/requests"); check("requester cancels pending", "Request cancelled" in txt(r))
a.post(f"/requests/new/{cid_}", dict(wanted_skill_id=py, offered_skill_id=py), page=f"/requests/new/{cid_}")
cur.execute("SELECT id FROM exchange_requests WHERE receiver_id=%s AND status='pending'", (cid_,)); rid3 = cur.fetchone()[0]
r = c.post(f"/requests/{rid3}/reject", page="/requests"); check("receiver rejects", "Request rejected" in txt(r))
check("requester told of rejection", "declined your exchange request" in txt(a.get("/notifications")))

print("8. Sessions")
def sess(b, d, t, desc="Intro to Python basics", ex=rid): return b.post(f"/sessions/new/{ex}", dict(session_date=d, session_time=t, description=desc), page="/sessions")
now = skill.now_local(); tomorrow = (now + timedelta(days=1)).date().isoformat(); yesterday = (now - timedelta(days=1)).date().isoformat()
check("past date rejected (server-side)", "must be in the future" in txt(sess(a, yesterday, "10:00")))
check("bad time rejected", "valid session time" in txt(sess(a, tomorrow, "99:99")))
check("far-future date rejected", "6 months" in txt(sess(a, (now + timedelta(days=400)).date().isoformat(), "10:00")))
check("outsider cannot schedule", sess(c, tomorrow, "10:00").status_code == 404)
check("cannot schedule for non-accepted exchange", "only be scheduled for accepted" in txt(sess(a, tomorrow, "10:00", ex=rid2)))
r = sess(a, tomorrow, "10:00"); check("schedule session", "Session scheduled" in txt(r) and "Intro to Python basics" in txt(r))
check("partner notified of session", "scheduled a session" in txt(bb.get("/notifications")))
cur.execute("SELECT id FROM learning_sessions"); sid = cur.fetchone()[0]
r = bb.post(f"/sessions/{sid}/reschedule", dict(session_date=tomorrow, session_time="15:30", description="Moved to afternoon"), page="/sessions"); check("reschedule", "Session rescheduled" in txt(r) and "3:30 PM" in txt(r))
check("other student notified of change", "rescheduled your session" in txt(a.get("/notifications")))
check("cannot complete a future session", "on or after its date" in txt(a.post(f"/sessions/{sid}/complete", page="/sessions")))
r = a.post(f"/sessions/{sid}/cancel", page="/sessions"); check("cancel session", "Session cancelled" in txt(r))
check("cancel notifies partner", "cancelled the session" in txt(bb.get("/notifications")))
# a session for later today
later = now + timedelta(minutes=2)
if later.date() == now.date():
    sess(a, now.date().isoformat(), later.strftime("%H:%M"), "Today's session")
    cur.execute("SELECT id FROM learning_sessions WHERE description=%s", ("Today's session",)); s2 = cur.fetchone()[0]
    check("mark today's session completed", "marked completed" in txt(a.post(f"/sessions/{s2}/complete", page="/sessions")).lower())
    cur.execute("SELECT status FROM learning_sessions WHERE id=%s", (s2,)); check("session status = completed in DB", cur.fetchone()[0] == "completed")
else:
    sess(a, tomorrow, "10:00", "Another"); check("(skipped same-day completion near midnight)", True)

print("9. Completion + ratings")
check("cannot rate before completion", "only rate an exchange after" in txt(a.post(f"/exchanges/{rid}/rate", dict(rating=5), page="/requests")))
r = a.post(f"/requests/{rid}/complete", page="/requests"); check("complete exchange", "Exchange completed" in txt(r))
check("partner notified of completion", "marked your exchange as completed" in txt(bb.get("/notifications")))
check("outsider cannot rate", c.post(f"/exchanges/{rid}/rate", dict(rating=5), page="/requests").status_code == 404)
check("rating must be 1-5", "1 to 5" in txt(a.post(f"/exchanges/{rid}/rate", dict(rating=9), page="/requests")))
check("submit rating", "rating was saved" in txt(a.post(f"/exchanges/{rid}/rate", dict(rating=5, feedback="Great teacher!"), page="/requests")))
check("duplicate rating blocked", "already rated" in txt(a.post(f"/exchanges/{rid}/rate", dict(rating=1), page="/requests")))
check("other participant can rate too", "rating was saved" in txt(bb.post(f"/exchanges/{rid}/rate", dict(rating=4, feedback="Fast learner"), page="/requests")))
r = txt(bb.get("/profile")); check("received rating + feedback visible on profile", "Great teacher!" in r and "Fast learner" in r)
check("feedback history ('given') visible", "Feedback you've given" in txt(bb.get("/profile")))
check("avg rating on public profile", "<b>4.0</b>" in txt(c.get(f"/profile/{aid}")) and "<b>5.0</b>" in txt(c.get(f"/profile/{bid}")))

print("10. Notifications")
check("unread count badge shown", 'badge-dot' in txt(a.get("/dashboard")))
cur.execute("SELECT id FROM notifications WHERE student_id=%s AND NOT is_read LIMIT 1", (aid,)); nid = cur.fetchone()[0]
a.post(f"/notifications/{nid}/read", page="/notifications"); cur.execute("SELECT is_read FROM notifications WHERE id=%s", (nid,)); check("mark one as read", cur.fetchone()[0])
check("cannot read someone else's notification", c.post(f"/notifications/{nid}/read", page="/notifications").status_code == 404)
a.post("/notifications/read-all", page="/notifications"); cur.execute("SELECT COUNT(*) FROM notifications WHERE student_id=%s AND NOT is_read", (aid,)); check("mark all as read", cur.fetchone()[0] == 0)
check("history still lists old notifications", "accepted your exchange request" in txt(a.get("/notifications")))

print("11. Reports")
r = c.post("/report", dict(listing_id=py_listing, reason="Spam listing, please check"), page="/explore"); check("report a listing", "Report sent" in txt(r))
check("duplicate report handled", "already reported" in txt(c.post("/report", dict(listing_id=py_listing, reason="Spam listing, please check"), page="/explore")))
check("report needs a reason", "10-500" in txt(c.post("/report", dict(student_id=aid, reason="bad"), page="/explore")))

print("12. Admin / RBAC")
for path in ("/admin",): check(f"student blocked from {path}", a.get(path).status_code == 403)
check("student cannot suspend", bb.post(f"/admin/students/{cid_}/suspend", page="/explore").status_code == 403)
check("student cannot remove listing", bb.post(f"/admin/listings/{py_listing}/remove", page="/explore").status_code == 403)
check("anonymous blocked from admin", "Log in" in txt(Browser().get("/admin")))
cur.execute("INSERT INTO admin_roles (student_id) VALUES (%s)", (aid,))
r = a.get("/admin"); t = txt(r); check("admin can open dashboard", r.status_code == 200 and "Admin dashboard" in t)
check("admin stats are real (3 students)", re.search(r"<b>3</b><span>Registered students", t) is not None)
check("admin sees report", "Spam listing" in t)
r = a.post(f"/admin/students/{cid_}/suspend", page="/admin"); check("admin suspends account", "Account suspended" in txt(r))
check("suspended student is logged out", "Please log in" in txt(c.get("/dashboard")))
check("suspended student cannot log in", "suspended" in txt(login(Browser(), "charu@rathinam.in")))
check("suspended student hidden from explore", "Charu S" not in txt(a.get("/explore?q=python")))
r = a.post(f"/admin/students/{cid_}/restore", page="/admin"); check("admin restores account", "Account restored" in txt(r))
check("admin cannot suspend admin", "be suspended" in txt(a.post(f"/admin/students/{aid}/suspend", page="/admin")))
r = a.post(f"/admin/listings/{py_listing}/remove", page="/admin"); check("admin removes listing", "Listing removed" in txt(r))
check("owner notified of removal", "removed by an administrator" in txt(a.get("/notifications")))
a.post("/admin/reports/1/resolve", page="/admin"); cur.execute("SELECT status FROM reports WHERE id=1"); check("admin resolves report", cur.fetchone()[0] == "resolved")

print("13. Profile editing + misc")
r = a.post("/profile/edit", dict(full_name="Asha K", department="Mechanical", year_of_study="4", bio="Hello!", interests="Design"), page="/profile/edit"); check("edit profile", "Profile updated" in txt(r) and "Asha K" in txt(r))
png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
r = a.post("/profile/edit", dict(full_name="Asha K", department="Mechanical", year_of_study="4", profile_picture=(io.BytesIO(png), "me.png")), page="/profile/edit", content_type="multipart/form-data"); check("upload valid picture", "Profile updated" in txt(r))
r = a.post("/profile/edit", dict(full_name="Asha K", department="Mechanical", year_of_study="4", profile_picture=(io.BytesIO(b"<?php evil"), "me.png")), page="/profile/edit", content_type="multipart/form-data"); check("fake image rejected", "valid image" in txt(r))
r = a.post("/profile/edit", dict(full_name="Asha K", department="Mechanical", year_of_study="4", profile_picture=(io.BytesIO(png), "shell.php")), page="/profile/edit", content_type="multipart/form-data"); check("non-image extension rejected", "PNG, JPG or WEBP" in txt(r))
for p in ("/", "/dashboard", "/explore", "/matches", "/requests", "/sessions", "/notifications", "/profile", "/profile/edit", "/skills/add", "/admin"):
    check(f"page loads: {p}", a.get(p).status_code == 200)
check("404 page", Browser().get("/nope").status_code == 404)
check("SQL injection attempt is harmless", a.get("/explore?q=%27%3B+DROP+TABLE+students%3B--").status_code == 200)
cur.execute("SELECT COUNT(*) FROM students"); check("students table intact", cur.fetchone()[0] == 3)
cur.execute("SELECT 1 FROM pg_indexes WHERE indexname='uq_requests_active'"); check("DB unique index for active requests exists", cur.fetchone() is not None)

print(f"\n{passed} passed, {failed} failed"); sys.exit(1 if failed else 0)
