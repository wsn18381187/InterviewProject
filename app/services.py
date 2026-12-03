"""Business logic for certificates.

The important concurrency rules live here:
* every write takes WRITE_LOCK and a BEGIN IMMEDIATE transaction;
* bulk issuance checks/stores the idempotency record and all per-learner
  outputs in the same transaction;
* revocation changes status and writes the audit event in one transaction.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
from typing import Iterator

from fastapi import HTTPException

from .db import WRITE_LOCK, connect
from .domain import fetch_certificate_detail, insert_certificate
from .timeutil import now_utc_iso, to_local

SORT_EXPRESSIONS = {
    "learner": "l.name COLLATE NOCASE",
    "course": "co.title COLLATE NOCASE",
    "serial": "c.serial_number",
    "issueDate": "c.local_date",
}


def resolve_actor(email: str | None) -> dict:
    if not email:
        raise HTTPException(status_code=401, detail={"error": "actor_required"})
    conn = connect()
    try:
        row = conn.execute(
            """
            SELECT a.id AS admin_id, a.email, a.display_name, a.tenant_id,
                   t.code AS tenant_code, t.name AS tenant_name,
                   t.timezone AS tenant_timezone
            FROM admins a
            JOIN tenants t ON t.id = a.tenant_id
            WHERE a.email = ?
            """,
            (email,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=401, detail={"error": "unknown_actor"})
    return {
        "admin_id": row["admin_id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "tenant_id": row["tenant_id"],
        "tenant_code": row["tenant_code"],
        "tenant_name": row["tenant_name"],
        "tenant_timezone": row["tenant_timezone"],
    }


def validate_sort(sort: str, direction: str) -> tuple[str, str]:
    if sort not in SORT_EXPRESSIONS:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_sort", "allowed": list(SORT_EXPRESSIONS)},
        )
    direction = direction.lower()
    if direction not in ("asc", "desc"):
        raise HTTPException(status_code=400, detail={"error": "invalid_direction"})
    return SORT_EXPRESSIONS[sort], direction.upper()


def _where(tenant_id: int, search: str | None) -> tuple[str, list]:
    clauses = ["c.tenant_id = ?"]
    params: list = [tenant_id]
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(l.name LIKE ? OR c.serial_number LIKE ?)")
        params.extend([like, like])
    return " AND ".join(clauses), params


def list_certificates(actor: dict, search: str | None, page: int, page_size: int,
                      sort: str, direction: str) -> dict:
    expression, direction_sql = validate_sort(sort, direction)
    where, params = _where(actor["tenant_id"], search)
    offset = (page - 1) * page_size
    conn = connect()
    try:
        total = conn.execute(
            f"""
            SELECT COUNT(*) AS n
            FROM certificates c
            JOIN learners l ON l.id = c.learner_id
            JOIN courses co ON co.id = c.course_id
            WHERE {where}
            """,
            params,
        ).fetchone()["n"]
        rows = conn.execute(
            f"""
            SELECT c.id, c.serial_number, c.status, c.issued_at_utc, c.local_date,
                   l.name AS learner_name, co.title AS course_title
            FROM certificates c
            JOIN learners l ON l.id = c.learner_id
            JOIN courses co ON co.id = c.course_id
            WHERE {where}
            ORDER BY {expression} {direction_sql}, c.id ASC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()
    finally:
        conn.close()

    items = []
    for row in rows:
        _, local_datetime = to_local(row["issued_at_utc"], actor["tenant_timezone"])
        items.append({
            "id": row["id"],
            "serialNumber": row["serial_number"],
            "learnerName": row["learner_name"],
            "courseTitle": row["course_title"],
            "status": row["status"],
            "issuedAtUtc": row["issued_at_utc"],
            "localIssueDate": row["local_date"],
            "localIssueDateTime": local_datetime,
        })
    return {
        "items": items,
        "page": page,
        "pageSize": page_size,
        "total": total,
        "totalPages": (total + page_size - 1) // page_size if page_size else 0,
        "sort": sort,
        "direction": direction.lower(),
        "search": search or "",
    }


def get_certificate(actor: dict, certificate_id: int) -> dict:
    conn = connect()
    try:
        detail = fetch_certificate_detail(conn, actor["tenant_id"], certificate_id)
    finally:
        conn.close()
    if detail is None:
        raise HTTPException(status_code=404, detail={"error": "certificate_not_found"})
    return detail


def list_courses(actor: dict) -> list[dict]:
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT co.id, co.title,
                   (SELECT COUNT(*) FROM enrollments e
                    WHERE e.course_id = co.id AND e.tenant_id = co.tenant_id) AS learner_count,
                   (SELECT COUNT(*) FROM enrollments e
                    WHERE e.course_id = co.id AND e.tenant_id = co.tenant_id
                      AND e.status = 'completed') AS completed_count
            FROM courses co
            WHERE co.tenant_id = ?
            ORDER BY co.title COLLATE NOCASE ASC
            """,
            (actor["tenant_id"],),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "learnerCount": r["learner_count"],
            "completedCount": r["completed_count"],
        }
        for r in rows
    ]


def bulk_issue(actor: dict, payload: dict, idempotency_key: str | None) -> dict:
    if not idempotency_key or len(idempotency_key) > 255:
        raise HTTPException(
            status_code=400,
            detail={"error": "idempotency_key_required"},
        )
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail={"error": "invalid_payload"})
    try:
        course_id = int(payload.get("courseId"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail={"error": "course_id_required"})

    request_hash = hashlib.sha256(
        json.dumps(
            {"actor": actor["email"], "body": payload},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()

    with WRITE_LOCK:
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")

            existing = conn.execute(
                """
                SELECT request_hash, status, response_json
                FROM idempotency_keys
                WHERE tenant_id = ? AND key = ?
                """,
                (actor["tenant_id"], idempotency_key),
            ).fetchone()

            if existing is not None:
                if existing["request_hash"] != request_hash:
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "error": "idempotency_key_reused",
                            "message": "This idempotency key was used for a different request.",
                        },
                    )
                if existing["status"] == "completed":
                    conn.rollback()
                    return json.loads(existing["response_json"])
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail={"error": "operation_in_progress"},
                )

            now = now_utc_iso()
            conn.execute(
                """
                INSERT INTO idempotency_keys
                    (tenant_id, key, request_hash, status, created_at_utc)
                VALUES (?, ?, ?, 'in_progress', ?)
                """,
                (actor["tenant_id"], idempotency_key, request_hash, now),
            )

            course = conn.execute(
                "SELECT id, title FROM courses WHERE id = ? AND tenant_id = ?",
                (course_id, actor["tenant_id"]),
            ).fetchone()
            if course is None:
                conn.rollback()
                raise HTTPException(
                    status_code=404,
                    detail={"error": "course_not_found"},
                )

            rows = conn.execute(
                """
                SELECT e.id AS enrollment_id, e.status AS enrollment_status,
                       l.id AS learner_id, l.name AS learner_name,
                       c.id AS certificate_id, c.serial_number
                FROM enrollments e
                JOIN learners l ON l.id = e.learner_id
                LEFT JOIN certificates c
                  ON c.tenant_id = e.tenant_id
                 AND c.course_id = e.course_id
                 AND c.learner_id = e.learner_id
                WHERE e.course_id = ? AND e.tenant_id = ?
                ORDER BY l.id ASC
                """,
                (course_id, actor["tenant_id"]),
            ).fetchall()

            outcomes: list[dict] = []
            issued = skipped = failed = 0
            for row in rows:
                base = {
                    "learnerId": row["learner_id"],
                    "learnerName": row["learner_name"],
                    "certificateId": row["certificate_id"],
                    "serialNumber": row["serial_number"],
                }
                if row["enrollment_status"] != "completed":
                    skipped += 1
                    outcomes.append({**base, "outcome": "skipped", "reason": "incomplete_enrollment"})
                    continue
                if row["certificate_id"] is not None:
                    skipped += 1
                    outcomes.append({**base, "outcome": "skipped", "reason": "already_certified"})
                    continue

                conn.execute("SAVEPOINT issue_learner")
                try:
                    certificate_id, serial = insert_certificate(
                        conn,
                        tenant_id=actor["tenant_id"],
                        tenant_code=actor["tenant_code"],
                        tenant_timezone=actor["tenant_timezone"],
                        course_id=course_id,
                        learner_id=row["learner_id"],
                        enrollment_id=row["enrollment_id"],
                        issued_by=actor["email"],
                        issued_at_utc=now,
                    )
                    conn.execute("RELEASE SAVEPOINT issue_learner")
                    issued += 1
                    outcomes.append({
                        "learnerId": row["learner_id"],
                        "learnerName": row["learner_name"],
                        "outcome": "issued",
                        "reason": None,
                        "certificateId": certificate_id,
                        "serialNumber": serial,
                    })
                except sqlite3.IntegrityError:
                    conn.execute("ROLLBACK TO SAVEPOINT issue_learner")
                    conn.execute("RELEASE SAVEPOINT issue_learner")
                    existing_cert = conn.execute(
                        """
                        SELECT id, serial_number FROM certificates
                        WHERE tenant_id = ? AND course_id = ? AND learner_id = ?
                        """,
                        (actor["tenant_id"], course_id, row["learner_id"]),
                    ).fetchone()
                    skipped += 1
                    outcomes.append({
                        "learnerId": row["learner_id"],
                        "learnerName": row["learner_name"],
                        "outcome": "skipped",
                        "reason": "already_certified",
                        "certificateId": existing_cert["id"] if existing_cert else None,
                        "serialNumber": existing_cert["serial_number"] if existing_cert else None,
                    })
                except Exception:
                    conn.execute("ROLLBACK TO SAVEPOINT issue_learner")
                    conn.execute("RELEASE SAVEPOINT issue_learner")
                    failed += 1
                    outcomes.append({
                        "learnerId": row["learner_id"],
                        "learnerName": row["learner_name"],
                        "outcome": "failed",
                        "reason": "issuance_error",
                        "certificateId": None,
                        "serialNumber": None,
                    })

            summary = {
                "issued": issued,
                "skipped": skipped,
                "failed": failed,
                "total": len(outcomes),
            }
            response = {
                "operationId": f"{actor['tenant_id']}:{idempotency_key}",
                "idempotencyKey": idempotency_key,
                "courseId": course["id"],
                "courseTitle": course["title"],
                "issuedAtUtc": now,
                "outcomes": outcomes,
                "summary": summary,
            }
            response_json = json.dumps(response, separators=(",", ":"), sort_keys=True)
            conn.execute(
                """
                UPDATE idempotency_keys
                SET status = 'completed', response_json = ?, completed_at_utc = ?
                WHERE tenant_id = ? AND key = ?
                """,
                (response_json, now, actor["tenant_id"], idempotency_key),
            )
            conn.commit()
            return json.loads(response_json)
        except HTTPException:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()


def revoke_certificate(actor: dict, certificate_id: int) -> dict:
    with WRITE_LOCK:
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id, status FROM certificates WHERE id = ? AND tenant_id = ?",
                (certificate_id, actor["tenant_id"]),
            ).fetchone()
            if row is None:
                conn.rollback()
                raise HTTPException(status_code=404, detail={"error": "certificate_not_found"})

            changed = False
            if row["status"] == "active":
                now = now_utc_iso()
                conn.execute(
                    """
                    UPDATE certificates
                    SET status = 'revoked', revoked_at_utc = ?, revoked_by = ?
                    WHERE id = ? AND tenant_id = ? AND status = 'active'
                    """,
                    (now, actor["email"], certificate_id, actor["tenant_id"]),
                )
                try:
                    conn.execute(
                        """
                        INSERT INTO audit_events
                            (tenant_id, certificate_id, action, actor_email,
                             created_at_utc, detail)
                        VALUES (?, ?, 'revocation', ?, ?, ?)
                        """,
                        (
                            actor["tenant_id"],
                            certificate_id,
                            actor["email"],
                            now,
                            json.dumps({"reason": "manual_revocation"}),
                        ),
                    )
                except sqlite3.IntegrityError:
                    # The unique (certificate, action) index is the exactly-once guard.
                    pass
                changed = True

            detail = fetch_certificate_detail(conn, actor["tenant_id"], certificate_id)
            conn.commit()
            return {"changed": changed, "certificate": detail}
        except HTTPException:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        except Exception:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()


def export_csv_stream(actor: dict, search: str | None, sort: str,
                      direction: str) -> Iterator[str]:
    expression, direction_sql = validate_sort(sort, direction)
    where, params = _where(actor["tenant_id"], search)
    conn = connect()
    try:
        cursor = conn.execute(
            f"""
            SELECT l.name AS learner_name, co.title AS course_title,
                   c.serial_number, c.local_date
            FROM certificates c
            JOIN learners l ON l.id = c.learner_id
            JOIN courses co ON co.id = c.course_id
            WHERE {where}
            ORDER BY {expression} {direction_sql}, c.id ASC
            """,
            params,
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["learner_name", "course_title", "serial_number", "issue_date"])
        yield buffer.getvalue()

        while True:
            rows = cursor.fetchmany(2000)
            if not rows:
                break
            buffer = io.StringIO()
            writer = csv.writer(buffer, lineterminator="\n")
            for row in rows:
                writer.writerow([
                    row["learner_name"],
                    row["course_title"],
                    row["serial_number"],
                    row["local_date"],
                ])
            yield buffer.getvalue()
    finally:
        conn.close()
