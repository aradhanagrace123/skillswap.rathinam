-- SkillSwap database schema (PostgreSQL). Safe to run more than once.
-- Run with:  psql "$DATABASE_URL" -f schema.sql      (or:  flask --app app init-db)

CREATE TABLE IF NOT EXISTS students (
    id              SERIAL PRIMARY KEY,
    full_name       VARCHAR(100) NOT NULL,
    email           VARCHAR(255) NOT NULL,
    password_hash   TEXT NOT NULL,
    department      VARCHAR(100) NOT NULL,
    year_of_study   SMALLINT NOT NULL CHECK (year_of_study BETWEEN 1 AND 5),
    profile_picture VARCHAR(255),
    bio             TEXT NOT NULL DEFAULT '',
    interests       TEXT NOT NULL DEFAULT '',
    is_suspended    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- Second line of defence: the database itself also enforces the college domain.
    CONSTRAINT students_email_domain CHECK (email = lower(email) AND email LIKE '%@rathinam.in')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_students_email ON students (email);

-- One row per admin. Presence of a row = the student is an admin.
CREATE TABLE IF NOT EXISTS admin_roles (
    student_id  INTEGER PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
    role        VARCHAR(30) NOT NULL DEFAULT 'admin',
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Master list of skill names ("Python", "Graphic Design"...). Names are unique ignoring case,
-- so "python" and "Python" are the same skill and can be matched.
CREATE TABLE IF NOT EXISTS skills (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(60) NOT NULL,
    category    VARCHAR(40) NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_skills_name_lower ON skills (lower(name));

-- A student's listing: "I can teach X" or "I want to learn X".
CREATE TABLE IF NOT EXISTS student_skills (
    id          SERIAL PRIMARY KEY,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    skill_id    INTEGER NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
    skill_type  VARCHAR(5) NOT NULL CHECK (skill_type IN ('teach', 'learn')),
    level       VARCHAR(12) NOT NULL CHECK (level IN ('Beginner', 'Intermediate', 'Advanced')),
    description TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (student_id, skill_id, skill_type)
);
CREATE INDEX IF NOT EXISTS idx_student_skills_student ON student_skills (student_id);
CREATE INDEX IF NOT EXISTS idx_student_skills_lookup ON student_skills (skill_type, skill_id);

-- requester wants to LEARN wanted_skill_id (receiver teaches it)
-- and offers to TEACH offered_skill_id in return.
CREATE TABLE IF NOT EXISTS exchange_requests (
    id               SERIAL PRIMARY KEY,
    requester_id     INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    receiver_id      INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    wanted_skill_id  INTEGER NOT NULL REFERENCES skills(id),
    offered_skill_id INTEGER NOT NULL REFERENCES skills(id),
    message          TEXT NOT NULL DEFAULT '',
    status           VARCHAR(12) NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'accepted', 'rejected', 'cancelled', 'completed')),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (requester_id <> receiver_id)
);
CREATE INDEX IF NOT EXISTS idx_requests_requester ON exchange_requests (requester_id, status);
CREATE INDEX IF NOT EXISTS idx_requests_receiver  ON exchange_requests (receiver_id, status);
-- Prevents two ACTIVE (pending/accepted) requests for the exact same exchange.
CREATE UNIQUE INDEX IF NOT EXISTS uq_requests_active ON exchange_requests
    (requester_id, receiver_id, wanted_skill_id, offered_skill_id)
    WHERE status IN ('pending', 'accepted');

CREATE TABLE IF NOT EXISTS learning_sessions (
    id           SERIAL PRIMARY KEY,
    exchange_id  INTEGER NOT NULL REFERENCES exchange_requests(id) ON DELETE CASCADE,
    proposed_by  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    session_date DATE NOT NULL,
    session_time TIME NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    status       VARCHAR(12) NOT NULL DEFAULT 'scheduled'
                 CHECK (status IN ('scheduled', 'cancelled', 'completed')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_sessions_exchange ON learning_sessions (exchange_id);
CREATE INDEX IF NOT EXISTS idx_sessions_date ON learning_sessions (session_date, session_time);

CREATE TABLE IF NOT EXISTS notifications (
    id          SERIAL PRIMARY KEY,
    student_id  INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    kind        VARCHAR(20) NOT NULL DEFAULT 'info',
    message     TEXT NOT NULL,
    link        VARCHAR(255),
    related_id  INTEGER,                 -- e.g. the other student in a "match" notification
    is_read     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_notifications_student ON notifications (student_id, is_read, created_at DESC);

CREATE TABLE IF NOT EXISTS ratings (
    id          SERIAL PRIMARY KEY,
    exchange_id INTEGER NOT NULL REFERENCES exchange_requests(id) ON DELETE CASCADE,
    rater_id    INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    ratee_id    INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    rating      SMALLINT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    feedback    TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exchange_id, rater_id),      -- one rating per person per exchange
    CHECK (rater_id <> ratee_id)
);
CREATE INDEX IF NOT EXISTS idx_ratings_ratee ON ratings (ratee_id);

CREATE TABLE IF NOT EXISTS reports (
    id                  SERIAL PRIMARY KEY,
    reporter_id         INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    reported_student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    reported_listing_id INTEGER REFERENCES student_skills(id) ON DELETE SET NULL,
    listing_label       VARCHAR(140),    -- remembers what the listing was after it is removed
    reason              TEXT NOT NULL,
    status              VARCHAR(10) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at         TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports (status, created_at DESC);
