# AI Decision Log

- **Session:** `e996c57d-d59e-48ca-bd1a-22447471eb28`
- **Tool / model:** Claude Code CLI / `deepseek-flash`
- **Native evidence:** `ai/sessions/claude-code-e996c57d-d59e-48ca-bd1a-22447471eb28.jsonl`
- **Verification command:** `./verify.sh` — 75 checks across A1–A7

This log records material decisions, including one AI recommendation that was rejected, one accepted AI suggestion, and design trade-offs. Each entry names the session, the verification evidence, and the implementing commit.

## D1. Rejected AI recommendation: Node.js backend → Python/FastAPI

- **Context:** The backend had to be Go, Python, or Node with a mainstream framework, plus SQLite/MySQL/PostgreSQL. The frontend had to be React or Vue 3. The session had a one-hour limit.
- **AI recommendation:** Node.js 24 + Express + `better-sqlite3` + React, because a single language and synchronous SQLite transactions were judged the lowest-risk path in 60 minutes.
- **Candidate decision:** Rejected the Node recommendation and selected **Python 3.10 + FastAPI + stdlib `sqlite3` + React**. The candidate's stack choice is recorded in the session before implementation began.
- **Why / trade-off:** The candidate made the stack selection; the AI recommendation was not adopted. The consequence is a two-language stack and manual transaction handling through stdlib `sqlite3`, in exchange for keeping the backend in Python. The rationale belongs to the candidate and can be discussed in the follow-up interview.
- **Verification:** The Python implementation passed all 75 A1–A7 checks, including concurrent idempotency and the 100,000-row export (`./verify.sh`).
- **Commits:** `505456e` (FastAPI/SQLite scaffold), `adb6511` (API and idempotency logic), `a10fbcb` (verification harness).
- **Session evidence:** The AI recommendation and the candidate's "Python + React" answer are in the native JSONL export.

## D2. Accepted AI suggestion: idempotency table plus stored response in one transaction

- **Context:** A2 required the same bulk request and idempotency key to produce one logical operation under sequential and concurrent retries. A3 required a `409` when the key was reused with a different course or payload, without overwriting the first result.
- **AI suggestion:** Use an `idempotency_keys` table keyed by `(tenant_id, key)` that stores a canonical request hash and the complete response. Take a process-wide write lock and a `BEGIN IMMEDIATE` transaction so the key check, course validation, per-learner issuance, audit inserts, and response storage commit atomically. Return the stored response to later callers; return `409` on a hash mismatch.
- **Candidate decision:** Accepted and implemented. The unique `(tenant_id, course_id, learner_id)` certificate constraint and the unique `(certificate_id, action)` audit constraint provide the final database-level guards.
- **Verification evidence:**
  - A2 sequential calls: identical JSON, 4 issued / 1 skipped, exactly 4 certificates and 4 issuance audits.
  - A2 concurrent calls: six callers, all identical, exactly 2 West certificates created, one issuance audit per certificate.
  - A3: both different-course and different-payload reuse return `409`; certificate and audit counts do not move; the original key/body still returns the original result.
  - All checks pass in `./verify.sh`.
- **Commit:** `adb6511`.
- **Session evidence:** The design discussion and implementation happen in the same native session export.

## D3. Design trade-off: store a tenant-local `local_date` at issuance

- **Context:** A5 required tenant-local display and tenant-local calendar dates for list sorting and CSV; A6 required exact, stable ordering over 100,000 rows within 60 seconds.
- **Alternatives:** (a) compute the tenant-local date per row at query/export time from UTC, or (b) precompute and store `local_date` at issuance. Fixed UTC offsets were also considered and rejected because `Australia/Sydney` observes daylight saving time (A5 is specifically a DST case).
- **Decision:** Store `issued_at_utc` and `local_date`, computed with `zoneinfo` and the tenant's IANA timezone at issuance. Use `local_date` for list sort and CSV; compute the full local datetime for detail display. Index `(tenant_id, local_date)`.
- **Trade-off accepted:** If a tenant's timezone changes after certificates exist, historical `local_date` values would need a backfill. This is documented as a known defect. In exchange, the 100,000-row export avoids per-row timezone conversion and can sort in SQLite using a deterministic indexed column.
- **Verification evidence:** A5 checks the East `2026-01-11 00:30` and West `2026-01-10 21:30` displays and the CSV issue dates. A6 checks 100,000 rows, ascending local-date order, ties, exact CSV content, and byte-identical repeated exports. All 75 checks pass.
- **Commits:** `505456e` (schema/time helper), `adb6511` (sort and export).
- **Session evidence:** The candidate and AI discussed DST/local-date handling while planning A5 and A6 in the exported session.

## D4. Design trade-off: single-process write lock instead of a distributed queue

- **Context:** A2 required concurrent retry safety, but the assessment forbids production infrastructure, cloud deployment, and unrelated features. The app must run with one command on one machine.
- **Alternatives:** (a) rely only on SQLite transactions and let concurrent requests race on the unique key, (b) add a queue/worker or external lock service, or (c) serialise writes inside the process with a lock plus `BEGIN IMMEDIATE`.
- **Decision:** Use a process-wide `threading.Lock` around write transactions. This makes the idempotency check and the issuance transaction a single critical section, so concurrent callers wait and then receive the stored result. SQLite WAL keeps reads available.
- **Trade-off accepted:** This is a single-process design. Running multiple uvicorn workers or multiple hosts would require moving idempotency locking to the database or a distributed mechanism. This is listed in the README's known defects rather than hidden.
- **Verification evidence:** Six concurrent A2 requests return the same response and create exactly the expected certificates/audits (`./verify.sh`).
- **Commit:** `adb6511`.
- **Session evidence:** The concurrency approach was chosen during the planning and implementation turns in the native export.

## D5. Design trade-off: streaming export over a dedicated read connection

- **Context:** A6 required the certificate list to keep working while a 100,000-row export runs, and required deterministic ordering for equal sort keys.
- **Decision:** Stream the CSV in batches from a dedicated read connection while WAL mode allows the list endpoint to use other connections. Sort with `ORDER BY <requested key> <direction>, certificate.id ASC` so ties have a stable relative order across repeated exports.
- **Trade-off accepted:** The export holds a read transaction while streaming, and the server is still a single process; the design is appropriate for the assessment's scale and not a substitute for a production export worker.
- **Verification evidence:** A6 starts an export, requests the list during it (200, `total: 100000`), verifies 100,000 rows, exact filtered order, ties, and byte-identical repeated exports. All checks pass in `./verify.sh`.
- **Commits:** `adb6511` (API), `a10fbcb` (A6 test).
- **Session evidence:** A6 export concurrency was discussed and implemented in the native session.
