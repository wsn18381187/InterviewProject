"""Deterministic demo data used by the one-command quick start.

East uses Australia/Sydney and West uses Australia/Perth.  The two Alex Lee
certificates share the UTC instant 2026-01-10T13:30:00Z so acceptance scenario
A5 can be checked directly after startup.
"""
from __future__ import annotations

import sqlite3

from .db import transaction
from .domain import insert_certificate


def seed_if_empty(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) AS n FROM tenants").fetchone()["n"]
    if count:
        return
    with transaction(conn):
        _seed(conn)


def _seed(conn: sqlite3.Connection) -> None:
    east_id = _insert(conn, "tenants", {"code": "E", "name": "East", "timezone": "Australia/Sydney"})
    west_id = _insert(conn, "tenants", {"code": "W", "name": "West", "timezone": "Australia/Perth"})

    _insert(conn, "admins", {"tenant_id": east_id, "email": "alice@east.test", "display_name": "Alice East"})
    _insert(conn, "admins", {"tenant_id": west_id, "email": "bob@west.test", "display_name": "Bob West"})

    east_safety = _insert(conn, "courses", {"tenant_id": east_id, "title": "Safety 101"})
    west_safety = _insert(conn, "courses", {"tenant_id": west_id, "title": "Safety 101"})
    east_forklift = _insert(conn, "courses", {"tenant_id": east_id, "title": "Forklift Basics"})
    west_forklift = _insert(conn, "courses", {"tenant_id": west_id, "title": "Forklift Basics"})

    east_learners = {
        "Alex Lee": _insert(conn, "learners", {"tenant_id": east_id, "name": "Alex Lee", "email": "alex.lee@east.test"}),
        "Jamie Chen": _insert(conn, "learners", {"tenant_id": east_id, "name": "Jamie Chen", "email": "jamie.chen@east.test"}),
        "Priya Patel": _insert(conn, "learners", {"tenant_id": east_id, "name": "Priya Patel", "email": "priya.patel@east.test"}),
        "Sam Taylor": _insert(conn, "learners", {"tenant_id": east_id, "name": "Sam Taylor", "email": "sam.taylor@east.test"}),
        "Morgan Wu": _insert(conn, "learners", {"tenant_id": east_id, "name": "Morgan Wu", "email": "morgan.wu@east.test"}),
        "Dana Brooks": _insert(conn, "learners", {"tenant_id": east_id, "name": "Dana Brooks", "email": "dana.brooks@east.test"}),
    }
    west_learners = {
        "Alex Lee": _insert(conn, "learners", {"tenant_id": west_id, "name": "Alex Lee", "email": "alex.lee@west.test"}),
        "Jordan Blake": _insert(conn, "learners", {"tenant_id": west_id, "name": "Jordan Blake", "email": "jordan.blake@west.test"}),
        "Casey Nguyen": _insert(conn, "learners", {"tenant_id": west_id, "name": "Casey Nguyen", "email": "casey.nguyen@west.test"}),
        "Riley Adams": _insert(conn, "learners", {"tenant_id": west_id, "name": "Riley Adams", "email": "riley.adams@west.test"}),
    }

    enrollments: dict[tuple[int, str], int] = {}

    def enroll(course_id: int, learner_id: int, status: str) -> int:
        return _insert(
            conn,
            "enrollments",
            {
                "tenant_id": east_id if course_id in (east_safety, east_forklift) else west_id,
                "course_id": course_id,
                "learner_id": learner_id,
                "status": status,
            },
        )

    enrollments[(east_safety, "Alex Lee")] = enroll(east_safety, east_learners["Alex Lee"], "completed")
    enrollments[(east_safety, "Jamie Chen")] = enroll(east_safety, east_learners["Jamie Chen"], "completed")
    enrollments[(east_safety, "Priya Patel")] = enroll(east_safety, east_learners["Priya Patel"], "completed")
    enrollments[(east_safety, "Sam Taylor")] = enroll(east_safety, east_learners["Sam Taylor"], "incomplete")
    enrollments[(east_safety, "Morgan Wu")] = enroll(east_safety, east_learners["Morgan Wu"], "completed")
    enrollments[(east_safety, "Dana Brooks")] = enroll(east_safety, east_learners["Dana Brooks"], "completed")

    enrollments[(east_forklift, "Alex Lee")] = enroll(east_forklift, east_learners["Alex Lee"], "incomplete")
    enrollments[(east_forklift, "Jamie Chen")] = enroll(east_forklift, east_learners["Jamie Chen"], "completed")
    enrollments[(east_forklift, "Priya Patel")] = enroll(east_forklift, east_learners["Priya Patel"], "completed")
    enrollments[(east_forklift, "Sam Taylor")] = enroll(east_forklift, east_learners["Sam Taylor"], "completed")
    enrollments[(east_forklift, "Morgan Wu")] = enroll(east_forklift, east_learners["Morgan Wu"], "completed")

    enrollments[(west_safety, "Alex Lee")] = enroll(west_safety, west_learners["Alex Lee"], "completed")
    enrollments[(west_safety, "Jordan Blake")] = enroll(west_safety, west_learners["Jordan Blake"], "completed")
    enrollments[(west_safety, "Casey Nguyen")] = enroll(west_safety, west_learners["Casey Nguyen"], "incomplete")
    enrollments[(west_safety, "Riley Adams")] = enroll(west_safety, west_learners["Riley Adams"], "completed")

    enrollments[(west_forklift, "Jordan Blake")] = enroll(west_forklift, west_learners["Jordan Blake"], "completed")
    enrollments[(west_forklift, "Riley Adams")] = enroll(west_forklift, west_learners["Riley Adams"], "completed")

    west_safety_enrollment = enrollments[(west_safety, "Alex Lee")]
    east_safety_alex = enrollments[(east_safety, "Alex Lee")]
    east_safety_dana = enrollments[(east_safety, "Dana Brooks")]

    insert_certificate(
        conn,
        tenant_id=east_id,
        tenant_code="E",
        tenant_timezone="Australia/Sydney",
        course_id=east_safety,
        learner_id=east_learners["Alex Lee"],
        enrollment_id=east_safety_alex,
        issued_by="alice@east.test",
        issued_at_utc="2026-01-10T13:30:00Z",
    )
    insert_certificate(
        conn,
        tenant_id=west_id,
        tenant_code="W",
        tenant_timezone="Australia/Perth",
        course_id=west_safety,
        learner_id=west_learners["Alex Lee"],
        enrollment_id=west_safety_enrollment,
        issued_by="bob@west.test",
        issued_at_utc="2026-01-10T13:30:00Z",
    )
    insert_certificate(
        conn,
        tenant_id=east_id,
        tenant_code="E",
        tenant_timezone="Australia/Sydney",
        course_id=east_safety,
        learner_id=east_learners["Dana Brooks"],
        enrollment_id=east_safety_dana,
        issued_by="alice@east.test",
        issued_at_utc="2026-02-01T02:00:00Z",
    )


def _insert(conn: sqlite3.Connection, table: str, values: dict) -> int:
    columns = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    cur = conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
        tuple(values.values()),
    )
    return int(cur.lastrowid)


def main() -> None:
    from .db import connect, init_db

    init_db()
    conn = connect()
    try:
        seed_if_empty(conn)
        tenants = conn.execute("SELECT code, name, timezone FROM tenants ORDER BY id").fetchall()
    finally:
        conn.close()
    print("Database ready.")
    for tenant in tenants:
        print(f"  {tenant['code']}: {tenant['name']} ({tenant['timezone']})")


if __name__ == "__main__":
    main()
