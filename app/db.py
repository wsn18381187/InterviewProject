"""SQLite setup and connection helpers.

Writes are serialised through WRITE_LOCK so concurrent API requests cannot
interleave an idempotency check with the issuance transaction.  Reads use
their own connections; WAL mode lets an export stream while the list endpoint
keeps serving.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parent.parent
WRITE_LOCK = threading.Lock()


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH", str(ROOT / "data" / "app.db")))


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection, immediate: bool = True) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS tenants (
    id          INTEGER PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    timezone    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admins (
    id              INTEGER PRIMARY KEY,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    email           TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS courses (
    id          INTEGER PRIMARY KEY,
    tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
    title       TEXT NOT NULL,
    UNIQUE (tenant_id, title)
);

CREATE TABLE IF NOT EXISTS learners (
    id          INTEGER PRIMARY KEY,
    tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
    name        TEXT NOT NULL,
    email       TEXT
);

CREATE INDEX IF NOT EXISTS idx_learners_tenant_name
    ON learners(tenant_id, name);

CREATE TABLE IF NOT EXISTS enrollments (
    id          INTEGER PRIMARY KEY,
    tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
    course_id   INTEGER NOT NULL REFERENCES courses(id),
    learner_id  INTEGER NOT NULL REFERENCES learners(id),
    status      TEXT NOT NULL CHECK (status IN ('completed', 'incomplete')),
    UNIQUE (course_id, learner_id)
);

CREATE INDEX IF NOT EXISTS idx_enrollments_course
    ON enrollments(course_id);

CREATE TABLE IF NOT EXISTS certificates (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    course_id       INTEGER NOT NULL REFERENCES courses(id),
    learner_id      INTEGER NOT NULL REFERENCES learners(id),
    enrollment_id   INTEGER NOT NULL REFERENCES enrollments(id),
    serial_number   TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'revoked')),
    issued_at_utc   TEXT NOT NULL,
    local_date      TEXT NOT NULL,
    issued_by       TEXT NOT NULL,
    revoked_at_utc  TEXT,
    revoked_by      TEXT,
    UNIQUE (tenant_id, course_id, learner_id)
);

CREATE INDEX IF NOT EXISTS idx_certificates_tenant
    ON certificates(tenant_id);
CREATE INDEX IF NOT EXISTS idx_certificates_tenant_local_date
    ON certificates(tenant_id, local_date);
CREATE INDEX IF NOT EXISTS idx_certificates_tenant_learner
    ON certificates(tenant_id, learner_id);

CREATE TABLE IF NOT EXISTS audit_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    certificate_id  INTEGER NOT NULL REFERENCES certificates(id),
    action          TEXT NOT NULL CHECK (action IN ('issuance', 'revocation')),
    actor_email     TEXT NOT NULL,
    created_at_utc  TEXT NOT NULL,
    detail          TEXT,
    UNIQUE (certificate_id, action)
);

CREATE INDEX IF NOT EXISTS idx_audit_tenant_created
    ON audit_events(tenant_id, created_at_utc);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    tenant_id          INTEGER NOT NULL REFERENCES tenants(id),
    key                TEXT NOT NULL,
    request_hash       TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('in_progress', 'completed')),
    response_json      TEXT,
    created_at_utc     TEXT NOT NULL,
    completed_at_utc   TEXT,
    PRIMARY KEY (tenant_id, key)
);
"""


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.execute("PRAGMA journal_mode = WAL")
    finally:
        conn.close()


def ensure_initialized() -> None:
    init_db()
    from .seed import seed_if_empty

    conn = connect()
    try:
        seed_if_empty(conn)
    finally:
        conn.close()
