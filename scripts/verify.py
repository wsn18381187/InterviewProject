#!/usr/bin/env python3
"""Automated acceptance checks for A1-A7.

The script creates a temporary database, generates 100,000 East certificates,
starts uvicorn on a free port, exercises only the public HTTP API (plus direct
SQLite reads for before/after integrity counts), and prints PASS/FAIL per check.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALICE = "alice@east.test"
BOB = "bob@west.test"
FAILURES: list[str] = []
CHECKS = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}" + (f"  [{detail}]" if detail else ""))
        FAILURES.append(label)


def request(method: str, path: str, *, actor: str | None = None,
            body: dict | None = None, headers: dict | None = None,
            timeout: float = 120.0) -> tuple[int, bytes, str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if actor:
        req.add_header("X-Actor-Email", actor)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read(), response.headers.get("content-type", "")
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers.get("content-type", "")


def json_request(method: str, path: str, *, actor: str | None = None,
                 body: dict | None = None, headers: dict | None = None,
                 timeout: float = 120.0) -> tuple[int, dict]:
    status, raw, _ = request(method, path, actor=actor, body=body, headers=headers, timeout=timeout)
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, {}


def db_scalar(sql: str, params: tuple = ()):
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def db_rows(sql: str, params: tuple = ()):
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def scenario(name: str, fn) -> None:
    print(f"\n== {name} ==")
    try:
        fn()
    except Exception as error:  # keep going so later scenarios still run
        check(f"{name}: completed without exception", False, repr(error))


def a1_tenant_isolation() -> None:
    status, data = json_request("GET", "/api/certificates?search=Alex", actor=BOB)
    check("A1 Bob list returns 200", status == 200, str(status))
    items = data.get("items", [])
    check(
        "A1 Bob list contains only West serials",
        bool(items) and all(str(item.get("serialNumber", "")).startswith("CERT-W-") for item in items),
        str([item.get("serialNumber") for item in items]),
    )
    west_total = db_scalar("SELECT COUNT(*) FROM certificates WHERE tenant_id = 2")
    check("A1 Bob list total matches West certificates", data.get("total") == west_total,
          f"{data.get('total')} vs {west_total}")

    status, _ = json_request("GET", "/api/certificates/1", actor=BOB)
    check("A1 cross-tenant detail returns 404", status == 404, str(status))

    status, raw, _ = request("GET", "/api/certificates/export?search=Alex", actor=BOB)
    text = raw.decode("utf-8")
    check("A1 Bob export returns 200", status == 200, str(status))
    check("A1 Bob export has no East serials", "CERT-E-" not in text, text[:200])
    check("A1 Bob export contains the West Alex row", "CERT-W-00000002" in text, text[:200])

    east_certs_before = db_scalar("SELECT COUNT(*) FROM certificates WHERE tenant_id = 1")
    east_audits_before = db_scalar("SELECT COUNT(*) FROM audit_events WHERE tenant_id = 1")
    status, data = json_request(
        "POST", "/api/certificates/bulk-issue", actor=BOB,
        body={"courseId": 1}, headers={"Idempotency-Key": "a1-bob-east"},
    )
    check("A1 cross-tenant bulk issue is rejected with 404", status == 404, str(status))
    check("A1 cross-tenant bulk issue creates no East certificates",
          db_scalar("SELECT COUNT(*) FROM certificates WHERE tenant_id = 1") == east_certs_before)
    check("A1 cross-tenant bulk issue creates no East audit events",
          db_scalar("SELECT COUNT(*) FROM audit_events WHERE tenant_id = 1") == east_audits_before)
    check("A1 cross-tenant bulk issue leaves no idempotency row",
          db_scalar("SELECT COUNT(*) FROM idempotency_keys WHERE tenant_id = 2 AND key = 'a1-bob-east'") == 0)


def a5_timezone_and_local_date() -> None:
    status, east = json_request("GET", "/api/certificates/1", actor=ALICE)
    check("A5 East detail returns 200", status == 200, str(status))
    check("A5 East UTC timestamp preserved", east.get("issuedAtUtc") == "2026-01-10T13:30:00Z",
          str(east.get("issuedAtUtc")))
    check("A5 East local datetime is 2026-01-11 00:30",
          east.get("localIssueDateTime") == "2026-01-11 00:30", str(east.get("localIssueDateTime")))
    check("A5 East local date is 2026-01-11", east.get("localIssueDate") == "2026-01-11",
          str(east.get("localIssueDate")))

    status, west = json_request("GET", "/api/certificates/2", actor=BOB)
    check("A5 West detail returns 200", status == 200, str(status))
    check("A5 West local datetime is 2026-01-10 21:30",
          west.get("localIssueDateTime") == "2026-01-10 21:30", str(west.get("localIssueDateTime")))
    check("A5 West local date is 2026-01-10", west.get("localIssueDate") == "2026-01-10",
          str(west.get("localIssueDate")))

    status, east_list = json_request(
        "GET", "/api/certificates?search=Alex%20Lee&sort=issueDate&direction=asc", actor=ALICE
    )
    check("A5 East list sorted by issueDate returns 200", status == 200, str(status))
    check("A5 East list item uses local calendar date",
          [item.get("localIssueDate") for item in east_list.get("items", [])] == ["2026-01-11"],
          str([item.get("localIssueDate") for item in east_list.get("items", [])]))

    status, raw, _ = request(
        "GET", "/api/certificates/export?search=Alex%20Lee&sort=issueDate&direction=asc", actor=ALICE
    )
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    check("A5 East CSV issue_date is 2026-01-11",
          status == 200 and len(rows) == 2 and rows[1][3] == "2026-01-11", str(rows[:2]))

    status, raw, _ = request(
        "GET", "/api/certificates/export?search=Alex%20Lee&sort=issueDate&direction=asc", actor=BOB
    )
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    check("A5 West CSV issue_date is 2026-01-10",
          status == 200 and len(rows) == 2 and rows[1][3] == "2026-01-10", str(rows[:2]))


def a4_learner_outcomes() -> None:
    status, data = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 1}, headers={"Idempotency-Key": "a4-safety"},
    )
    check("A4 bulk issue returns 200", status == 200, str(status))
    outcomes = {row["learnerName"]: row for row in data.get("outcomes", [])}
    check("A4 summary is 3 issued / 3 skipped / 0 failed",
          data.get("summary") == {"issued": 3, "skipped": 3, "failed": 0, "total": 6},
          str(data.get("summary")))
    for name in ("Jamie Chen", "Priya Patel", "Morgan Wu"):
        row = outcomes.get(name, {})
        check(f"A4 {name} is issued with a serial",
              row.get("outcome") == "issued" and bool(row.get("serialNumber")), str(row))
    for name in ("Alex Lee", "Dana Brooks"):
        row = outcomes.get(name, {})
        check(f"A4 {name} is skipped as already certified",
              row.get("outcome") == "skipped" and row.get("reason") == "already_certified", str(row))
    sam = outcomes.get("Sam Taylor", {})
    check("A4 Sam Taylor is skipped for incomplete enrollment",
          sam.get("outcome") == "skipped" and sam.get("reason") == "incomplete_enrollment", str(sam))
    check("A4 incomplete learner has no certificate",
          db_scalar(
              "SELECT COUNT(*) FROM certificates c JOIN learners l ON l.id = c.learner_id "
              "WHERE c.course_id = 1 AND l.name = 'Sam Taylor'"
          ) == 0)
    check("A4 each completed learner has exactly one certificate",
          db_scalar(
              "SELECT COUNT(*) FROM ("
              "  SELECT c.learner_id, COUNT(*) AS n FROM certificates c "
              "  WHERE c.course_id = 1 GROUP BY c.learner_id HAVING n <> 1"
              ")"
          ) == 0)
    check("A4 every course-1 certificate has exactly one issuance audit",
          db_scalar(
              "SELECT COUNT(*) FROM ("
              "  SELECT c.id, COUNT(a.id) AS n FROM certificates c "
              "  LEFT JOIN audit_events a ON a.certificate_id = c.id AND a.action = 'issuance' "
              "  WHERE c.course_id = 1 GROUP BY c.id HAVING n <> 1"
              ")"
          ) == 0)


def a2_retry_safety() -> None:
    status1, first = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 3}, headers={"Idempotency-Key": "a2-forklift"},
    )
    status2, second = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 3}, headers={"Idempotency-Key": "a2-forklift"},
    )
    check("A2 sequential calls both return 200", status1 == 200 and status2 == 200,
          f"{status1}/{status2}")
    check("A2 sequential calls return the same logical result", first == second)
    check("A2 Forklift summary is 4 issued / 1 skipped",
          first.get("summary") == {"issued": 4, "skipped": 1, "failed": 0, "total": 5},
          str(first.get("summary")))
    check("A2 Forklift has one certificate per learner",
          db_scalar("SELECT COUNT(*) FROM certificates WHERE course_id = 3") == 4)
    check("A2 Forklift has one issuance audit per certificate",
          db_scalar(
              "SELECT COUNT(*) FROM ("
              "  SELECT c.id, COUNT(a.id) AS n FROM certificates c "
              "  LEFT JOIN audit_events a ON a.certificate_id = c.id AND a.action = 'issuance' "
              "  WHERE c.course_id = 3 GROUP BY c.id HAVING n <> 1"
              ")"
          ) == 0)

    def concurrent_call(_):
        return json_request(
            "POST", "/api/certificates/bulk-issue", actor=BOB,
            body={"courseId": 2}, headers={"Idempotency-Key": "a2-west-concurrent"},
        )

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(concurrent_call, range(6)))
    statuses = [status for status, _ in results]
    bodies = [body for _, body in results]
    check("A2 all concurrent callers return 200", all(status == 200 for status in statuses), str(statuses))
    check("A2 all concurrent callers receive the same outcome",
          all(body == bodies[0] for body in bodies))
    check("A2 concurrent West summary is 2 issued / 2 skipped",
          bodies[0].get("summary") == {"issued": 2, "skipped": 2, "failed": 0, "total": 4},
          str(bodies[0].get("summary")))
    check("A2 concurrent run created exactly 2 certificates",
          db_scalar("SELECT COUNT(*) FROM certificates WHERE course_id = 2") == 3,
          str(db_scalar("SELECT COUNT(*) FROM certificates WHERE course_id = 2")))
    check("A2 concurrent run has one issuance audit per certificate",
          db_scalar(
              "SELECT COUNT(*) FROM ("
              "  SELECT c.id, COUNT(a.id) AS n FROM certificates c "
              "  LEFT JOIN audit_events a ON a.certificate_id = c.id AND a.action = 'issuance' "
              "  WHERE c.course_id = 2 GROUP BY c.id HAVING n <> 1"
              ")"
          ) == 0)


def a3_key_misuse() -> None:
    east_before = db_scalar("SELECT COUNT(*) FROM certificates WHERE tenant_id = 1")
    east_audits_before = db_scalar("SELECT COUNT(*) FROM audit_events WHERE tenant_id = 1")

    status, data = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 1}, headers={"Idempotency-Key": "a2-forklift"},
    )
    check("A3 reusing a key with a different course returns 409", status == 409, str(status))
    check("A3 409 identifies idempotency key reuse",
          data.get("detail", {}).get("error") == "idempotency_key_reused", str(data))

    status, data = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 3, "note": "different payload"}, headers={"Idempotency-Key": "a2-forklift"},
    )
    check("A3 reusing a key with a different payload returns 409", status == 409, str(status))

    check("A3 no second operation was executed",
          db_scalar("SELECT COUNT(*) FROM certificates WHERE tenant_id = 1") == east_before)
    check("A3 no second operation wrote audit events",
          db_scalar("SELECT COUNT(*) FROM audit_events WHERE tenant_id = 1") == east_audits_before)

    status, data = json_request(
        "POST", "/api/certificates/bulk-issue", actor=ALICE,
        body={"courseId": 3}, headers={"Idempotency-Key": "a2-forklift"},
    )
    check("A3 original key still returns the original result", status == 200 and data.get("courseId") == 3,
          f"{status} {data.get('courseId')}")


def a7_revocation_audit() -> None:
    status, first = json_request("POST", "/api/certificates/1/revoke", actor=ALICE)
    check("A7 first revocation returns 200", status == 200, str(status))
    check("A7 first revocation changes status", first.get("changed") is True, str(first.get("changed")))
    cert = first.get("certificate", {})
    check("A7 certificate is revoked", cert.get("status") == "revoked", str(cert.get("status")))
    actions = [event.get("action") for event in cert.get("auditEvents", [])]
    check("A7 first revocation writes exactly one revocation audit",
          actions.count("revocation") == 1 and actions.count("issuance") == 1, str(actions))

    status, second = json_request("POST", "/api/certificates/1/revoke", actor=ALICE)
    check("A7 repeated revocation returns 200", status == 200, str(status))
    check("A7 repeated revocation reports no change", second.get("changed") is False,
          str(second.get("changed")))
    repeat_actions = [event.get("action") for event in second.get("certificate", {}).get("auditEvents", [])]
    check("A7 repeated revocation does not duplicate the audit",
          repeat_actions.count("revocation") == 1, str(repeat_actions))
    check("A7 database has exactly one revocation audit",
          db_scalar(
              "SELECT COUNT(*) FROM audit_events WHERE certificate_id = 1 AND action = 'revocation'"
          ) == 1)


def a6_export_growth() -> None:
    status, data = json_request(
        "GET", "/api/certificates?search=Scale%20Learner&page=1&pageSize=20"
        "&sort=issueDate&direction=asc", actor=ALICE,
    )
    check("A6 scale search returns 200", status == 200, str(status))
    check("A6 scale search matches 100,000 rows", data.get("total") == 100_000,
          str(data.get("total")))

    export_path = (
        "/api/certificates/export?search=Scale%20Learner&sort=issueDate&direction=asc"
    )
    first_export: dict = {}

    def run_first_export():
        started = time.perf_counter()
        status, raw, _ = request("GET", export_path, actor=ALICE, timeout=120)
        first_export.update(
            status=status, raw=raw, elapsed=time.perf_counter() - started
        )

    thread = threading.Thread(target=run_first_export)
    thread.start()
    time.sleep(0.05)
    list_started = time.perf_counter()
    list_status, list_data = json_request(
        "GET", "/api/certificates?search=Scale%20Learner&page=1&pageSize=20"
        "&sort=issueDate&direction=asc", actor=ALICE, timeout=60,
    )
    list_elapsed = time.perf_counter() - list_started
    thread.join()

    check("A6 first export returns 200", first_export.get("status") == 200,
          str(first_export.get("status")))
    check("A6 first export completes within 60 seconds", first_export.get("elapsed", 999) < 60,
          f"{first_export.get('elapsed', 999):.2f}s")
    check("A6 certificate list succeeds while export runs",
          list_status == 200 and list_data.get("total") == 100_000,
          f"status={list_status} total={list_data.get('total')} list={list_elapsed:.2f}s")

    raw = first_export.get("raw", b"")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    header = rows[0] if rows else []
    data_rows = rows[1:]
    check("A6 CSV header is exact",
          header == ["learner_name", "course_title", "serial_number", "issue_date"], str(header))
    check("A6 CSV contains exactly 100,000 data rows", len(data_rows) == 100_000,
          str(len(data_rows)))
    check("A6 CSV has one header plus 100,000 data lines",
          raw.count(b"\n") == 100_001, str(raw.count(b"\n")))
    serials = [row[2] for row in data_rows]
    check("A6 all CSV serials are East scale serials",
          all(serial.startswith("CERT-E-SCALE-") for serial in serials))
    check("A6 all CSV serials are unique", len(set(serials)) == 100_000,
          str(len(set(serials))))
    issue_dates = [row[3] for row in data_rows]
    check("A6 issue_date is a tenant-local calendar date",
          all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in issue_dates))
    check("A6 requested sort is ascending", issue_dates == sorted(issue_dates))
    check("A6 data contains ties on the requested sort field",
          len(set(issue_dates)) < 100_000, str(len(set(issue_dates))))
    check("A6 data contains ties on learner name",
          len({row[0] for row in data_rows}) < 100_000)

    expected = db_rows(
        """
        SELECT l.name, co.title, c.serial_number, c.local_date
        FROM certificates c
        JOIN learners l ON l.id = c.learner_id
        JOIN courses co ON co.id = c.course_id
        WHERE c.tenant_id = 1
          AND (l.name LIKE ? OR c.serial_number LIKE ?)
        ORDER BY c.local_date ASC, c.id ASC
        """,
        ("%Scale Learner%", "%Scale Learner%"),
    )
    expected_rows = [[str(value) for value in row] for row in expected]
    check("A6 CSV exactly matches the filtered rows in requested order",
          data_rows == expected_rows)

    started = time.perf_counter()
    status, raw2, _ = request("GET", export_path, actor=ALICE, timeout=120)
    elapsed2 = time.perf_counter() - started
    check("A6 second export returns 200", status == 200, str(status))
    check("A6 second export completes within 60 seconds", elapsed2 < 60, f"{elapsed2:.2f}s")
    check("A6 repeated exports are byte-identical (stable equal-key order)", raw == raw2,
          f"{len(raw)} vs {len(raw2)}")


def main() -> int:
    global BASE, DB_PATH
    tmp_dir = Path(tempfile.mkdtemp(prefix="cert-verify-"))
    DB_PATH = str(tmp_dir / "verify.db")
    log_path = tmp_dir / "server.log"

    print(f"Temporary database: {DB_PATH}")
    print("Generating 100,000 East certificates…")
    generation = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_100k.py"), "--db", DB_PATH],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    print(generation.stdout.strip())
    if generation.returncode != 0:
        print(generation.stderr)
        return 1

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    BASE = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["DB_PATH"] = DB_PATH
    log_file = open(log_path, "w")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )

    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                status, _, _ = request("GET", "/api/health", timeout=2)
                if status == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            print("Server did not become healthy.")
            log_file.flush()
            print(log_path.read_text()[-4000:])
            return 1

        scenario("A1 tenant isolation", a1_tenant_isolation)
        scenario("A5 DST and tenant-local date", a5_timezone_and_local_date)
        scenario("A4 learner outcomes", a4_learner_outcomes)
        scenario("A2 retry safety", a2_retry_safety)
        scenario("A3 idempotency key misuse", a3_key_misuse)
        scenario("A7 revocation audit", a7_revocation_audit)
        scenario("A6 export growth", a6_export_growth)

        print("\n" + "=" * 60)
        if FAILURES:
            print(f"FAILED: {len(FAILURES)} of {CHECKS} checks")
            for failure in FAILURES:
                print(f"  - {failure}")
            return 1
        print(f"PASSED: all {CHECKS} checks across A1-A7")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log_file.close()


if __name__ == "__main__":
    raise SystemExit(main())
