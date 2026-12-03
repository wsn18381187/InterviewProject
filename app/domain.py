"""Certificate domain helpers shared by the API and the seed generator."""
from __future__ import annotations

import json
import sqlite3
from uuid import uuid4

from .timeutil import local_date, now_utc_iso, to_local


def serial_for(tenant_code: str, certificate_id: int) -> str:
    return f"CERT-{tenant_code}-{certificate_id:08d}"


def insert_certificate(
    conn: sqlite3.Connection,
    *,
    tenant_id: int,
    tenant_code: str,
    tenant_timezone: str,
    course_id: int,
    learner_id: int,
    enrollment_id: int,
    issued_by: str,
    issued_at_utc: str | None = None,
) -> tuple[int, str]:
    """Insert one certificate plus its exactly-once issuance audit event.

    The caller must already hold a write transaction (and WRITE_LOCK).
    """
    issued_at = issued_at_utc or now_utc_iso()
    placeholder = f"pending-{uuid4().hex}"
    cur = conn.execute(
        """
        INSERT INTO certificates
            (tenant_id, course_id, learner_id, enrollment_id, serial_number,
             status, issued_at_utc, local_date, issued_by)
        VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)
        """,
        (
            tenant_id,
            course_id,
            learner_id,
            enrollment_id,
            placeholder,
            issued_at,
            local_date(issued_at, tenant_timezone),
            issued_by,
        ),
    )
    certificate_id = int(cur.lastrowid)
    serial = serial_for(tenant_code, certificate_id)
    conn.execute(
        "UPDATE certificates SET serial_number = ? WHERE id = ?",
        (serial, certificate_id),
    )
    conn.execute(
        """
        INSERT INTO audit_events
            (tenant_id, certificate_id, action, actor_email, created_at_utc, detail)
        VALUES (?, ?, 'issuance', ?, ?, ?)
        """,
        (
            tenant_id,
            certificate_id,
            issued_by,
            issued_at,
            json.dumps({"courseId": course_id, "learnerId": learner_id}),
        ),
    )
    return certificate_id, serial


def fetch_certificate_detail(
    conn: sqlite3.Connection, tenant_id: int, certificate_id: int
) -> dict | None:
    row = conn.execute(
        """
        SELECT c.*, l.name AS learner_name, co.title AS course_title,
               t.timezone AS tenant_timezone, t.name AS tenant_name
        FROM certificates c
        JOIN learners l ON l.id = c.learner_id
        JOIN courses co ON co.id = c.course_id
        JOIN tenants t ON t.id = c.tenant_id
        WHERE c.id = ? AND c.tenant_id = ?
        """,
        (certificate_id, tenant_id),
    ).fetchone()
    if row is None:
        return None

    _, local_datetime = to_local(row["issued_at_utc"], row["tenant_timezone"])
    audits = conn.execute(
        """
        SELECT id, action, actor_email, created_at_utc, detail
        FROM audit_events
        WHERE certificate_id = ? AND tenant_id = ?
        ORDER BY id ASC
        """,
        (certificate_id, tenant_id),
    ).fetchall()

    return {
        "id": row["id"],
        "serialNumber": row["serial_number"],
        "courseId": row["course_id"],
        "courseTitle": row["course_title"],
        "learnerId": row["learner_id"],
        "learnerName": row["learner_name"],
        "status": row["status"],
        "issuedAtUtc": row["issued_at_utc"],
        "localIssueDate": row["local_date"],
        "localIssueDateTime": local_datetime,
        "tenantTimezone": row["tenant_timezone"],
        "issuedBy": row["issued_by"],
        "revokedAtUtc": row["revoked_at_utc"],
        "revokedBy": row["revoked_by"],
        "auditEvents": [
            {
                "id": a["id"],
                "action": a["action"],
                "actorEmail": a["actor_email"],
                "createdAtUtc": a["created_at_utc"],
                "detail": json.loads(a["detail"]) if a["detail"] else None,
            }
            for a in audits
        ],
    }
