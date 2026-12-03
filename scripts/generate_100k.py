#!/usr/bin/env python3
"""Generate 100,000 East certificates for the export growth scenario (A6).

This is deliberately an explicit, separate command: the normal quick start
only seeds the small demo dataset.  Use --reset to remove previously generated
scale data before regenerating.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=None, help="SQLite database path")
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()

    if args.db:
        os.environ["DB_PATH"] = str(Path(args.db).expanduser().resolve())

    from app.db import connect, db_path, init_db
    from app.seed import seed_if_empty
    from app.timeutil import local_date

    init_db()
    conn = connect()
    try:
        seed_if_empty(conn)
        tenant = conn.execute(
            "SELECT id, code, timezone FROM tenants WHERE code = 'E'"
        ).fetchone()
        admin = conn.execute(
            "SELECT email FROM admins WHERE tenant_id = ?", (tenant["id"],)
        ).fetchone()
        tenant_id = tenant["id"]
        tz_name = tenant["timezone"]
        issued_by = admin["email"]

        course = conn.execute(
            "SELECT id FROM courses WHERE tenant_id = ? AND title = ?",
            (tenant_id, "Scale Test 101"),
        ).fetchone()

        if course is not None:
            existing = conn.execute(
                "SELECT COUNT(*) AS n FROM certificates WHERE course_id = ? AND tenant_id = ?",
                (course["id"], tenant_id),
            ).fetchone()["n"]
            if existing >= args.count and not args.reset:
                print(
                    f"Scale dataset already present ({existing} certificates). "
                    "Use --reset to rebuild."
                )
                return

            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    DELETE FROM audit_events
                    WHERE certificate_id IN (
                        SELECT id FROM certificates WHERE course_id = ? AND tenant_id = ?
                    )
                    """,
                    (course["id"], tenant_id),
                )
                conn.execute(
                    "DELETE FROM certificates WHERE course_id = ? AND tenant_id = ?",
                    (course["id"], tenant_id),
                )
                conn.execute(
                    "DELETE FROM enrollments WHERE course_id = ? AND tenant_id = ?",
                    (course["id"], tenant_id),
                )
                conn.execute(
                    "DELETE FROM learners WHERE tenant_id = ? AND email LIKE 'scale.%@east.test'",
                    (tenant_id,),
                )
                conn.execute("DELETE FROM courses WHERE id = ?", (course["id"],))
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            course = None

        started = time.perf_counter()
        issued_cycle = [
            ("2026-03-01T00:30:00Z", local_date("2026-03-01T00:30:00Z", tz_name)),
            ("2026-03-01T13:30:00Z", local_date("2026-03-01T13:30:00Z", tz_name)),
            ("2026-03-02T00:30:00Z", local_date("2026-03-02T00:30:00Z", tz_name)),
        ]

        conn.execute("BEGIN IMMEDIATE")
        try:
            cur = conn.execute(
                "INSERT INTO courses (tenant_id, title) VALUES (?, ?)",
                (tenant_id, "Scale Test 101"),
            )
            course_id = int(cur.lastrowid)

            base_learner = (conn.execute("SELECT COALESCE(MAX(id), 0) AS n FROM learners").fetchone()["n"]) + 1
            base_enrollment = (conn.execute("SELECT COALESCE(MAX(id), 0) AS n FROM enrollments").fetchone()["n"]) + 1
            base_certificate = (conn.execute("SELECT COALESCE(MAX(id), 0) AS n FROM certificates").fetchone()["n"]) + 1

            batch = 5_000
            for start in range(0, args.count, batch):
                end = min(start + batch, args.count)
                learners = []
                enrollments = []
                certificates = []
                audits = []
                for i in range(start, end):
                    learner_id = base_learner + i
                    enrollment_id = base_enrollment + i
                    certificate_id = base_certificate + i
                    issued_at, issued_local_date = issued_cycle[i % len(issued_cycle)]
                    learners.append((
                        learner_id,
                        tenant_id,
                        f"Scale Learner {i % 500:04d}",
                        f"scale.{i:06d}@east.test",
                    ))
                    enrollments.append((
                        enrollment_id,
                        tenant_id,
                        course_id,
                        learner_id,
                        "completed",
                    ))
                    serial = f"CERT-E-SCALE-{i:07d}"
                    certificates.append((
                        certificate_id,
                        tenant_id,
                        course_id,
                        learner_id,
                        enrollment_id,
                        serial,
                        "active",
                        issued_at,
                        issued_local_date,
                        issued_by,
                    ))
                    audits.append((
                        tenant_id,
                        certificate_id,
                        "issuance",
                        issued_by,
                        issued_at,
                        '{"scale":true}',
                    ))

                conn.executemany(
                    "INSERT INTO learners (id, tenant_id, name, email) VALUES (?, ?, ?, ?)",
                    learners,
                )
                conn.executemany(
                    """
                    INSERT INTO enrollments (id, tenant_id, course_id, learner_id, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    enrollments,
                )
                conn.executemany(
                    """
                    INSERT INTO certificates
                        (id, tenant_id, course_id, learner_id, enrollment_id,
                         serial_number, status, issued_at_utc, local_date, issued_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    certificates,
                )
                conn.executemany(
                    """
                    INSERT INTO audit_events
                        (tenant_id, certificate_id, action, actor_email, created_at_utc, detail)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    audits,
                )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

        elapsed = time.perf_counter() - started
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM certificates WHERE course_id = ?", (course_id,)
        ).fetchone()["n"]
        print(
            f"Generated {total} East certificates in {elapsed:.2f}s "
            f"(course_id={course_id}, db={db_path().resolve()})"
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
