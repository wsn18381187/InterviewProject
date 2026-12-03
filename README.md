# Certificate Admin Console

A small multi-tenant admin console for a training platform. Tenant admins review course completions, issue certificates in bulk, revoke them, and export certificate data.

Built for the Ocean AI Labs Beijing technical interview assessment.

## Stack

- **Backend:** Python 3.10+, FastAPI, SQLite (Python standard-library `sqlite3`, WAL mode)
- **Frontend:** React 18 + Vite
- **Auth model:** no login UI. One seeded admin per tenant; the actor is identified by the `X-Actor-Email` request header.
- **Database:** a real SQLite file at `data/app.db` (created on first start).

## One-command quick start

Prerequisites: Python 3.10+, Node.js 18+, npm.

```bash
./start.sh
```

This single command:

1. creates `.venv` if needed and installs `requirements.txt`;
2. installs the frontend packages and builds the React app;
3. initializes and seeds the SQLite demo data if the database is empty;
4. starts the complete app at <http://127.0.0.1:3000>.

Use `PORT=3001 HOST=0.0.0.0 ./start.sh` to change the address.

The frontend is served by the same FastAPI process as the API, so no second server is needed. For frontend development, `npm --prefix web run dev` runs Vite on port 5173 and proxies `/api` to port 3000.

### Reset demo data

Stop the server, remove the database, and start again:

```bash
rm -f data/app.db data/app.db-wal data/app.db-shm
./start.sh
```

## Actor / tenant context

| Header value | Admin | Tenant | Timezone |
|---|---|---|---|
| `alice@east.test` | Alice East | East | `Australia/Sydney` |
| `bob@west.test` | Bob West | West | `Australia/Perth` |

```bash
curl -H 'X-Actor-Email: alice@east.test' http://127.0.0.1:3000/api/me
```

The tenant is always derived server-side from the actor. Clients never send a tenant ID. Unknown actors receive `401`.

## Demo data

Both tenants contain a course titled **Safety 101** and a learner named **Alex Lee**. The seed is deterministic:

| Entity | Details |
|---|---|
| East tenant | id 1, code `E`, `Australia/Sydney`; admin `alice@east.test` |
| West tenant | id 2, code `W`, `Australia/Perth`; admin `bob@west.test` |
| East Safety 101 | course id 1 |
| West Safety 101 | course id 2 |
| East Forklift Basics | course id 3 |
| West Forklift Basics | course id 4 |
| East Alex Lee certificate | id 1, `CERT-E-00000001`, UTC `2026-01-10T13:30:00Z`, local `2026-01-11 00:30` |
| West Alex Lee certificate | id 2, `CERT-W-00000002`, UTC `2026-01-10T13:30:00Z`, local `2026-01-10 21:30` |
| East Dana Brooks certificate | id 3, `CERT-E-00000003`, UTC `2026-02-01T02:00:00Z`, local `2026-02-01 13:00` |

East Safety 101 enrollments: Alex Lee (completed, already certified), Jamie Chen / Priya Patel / Morgan Wu (completed), Sam Taylor (incomplete), Dana Brooks (completed, already certified).

East Forklift Basics: Alex Lee (incomplete), Jamie Chen / Priya Patel / Sam Taylor / Morgan Wu (completed).

West Safety 101: Alex Lee (completed, already certified), Jordan Blake / Riley Adams (completed), Casey Nguyen (incomplete).

## API summary

All endpoints except `/api/health` require `X-Actor-Email`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness |
| GET | `/api/me` | Current actor + tenant |
| GET | `/api/courses` | Tenant courses + learner counts |
| GET | `/api/certificates` | List/search/paginate/sort |
| GET | `/api/certificates/{id}` | Detail + audit events |
| POST | `/api/certificates/bulk-issue` | Bulk issue; requires `Idempotency-Key` |
| POST | `/api/certificates/{id}/revoke` | Revoke; idempotent |
| GET | `/api/certificates/export` | CSV export preserving search/sort |

List/export query parameters:

- `search` — matches learner name or serial number
- `page` (default 1), `pageSize` (default 20, max 100)
- `sort` — `learner`, `course`, `serial`, or `issueDate`
- `direction` — `asc` or `desc`

Every ORDER BY ends with `certificate.id ASC`, which makes equal sort keys deterministic across repeated exports.

## Reproducing A1–A7

Start the app first and set a base URL:

```bash
BASE=http://127.0.0.1:3000
```

The commands use `python3 -m json.tool` only for readability; `jq` is optional.

### A1. Tenant isolation

Bob (West) must not see or mutate East data.

```bash
# West-only list
curl -s -H 'X-Actor-Email: bob@west.test' \
  "$BASE/api/certificates?search=Alex" | python3 -m json.tool

# Cross-tenant detail -> 404
curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'X-Actor-Email: bob@west.test' "$BASE/api/certificates/1"

# Cross-tenant bulk issue -> 404
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  -H 'X-Actor-Email: bob@west.test' \
  -H 'Idempotency-Key: a1-cross-tenant' \
  -H 'Content-Type: application/json' \
  -d '{"courseId":1}' "$BASE/api/certificates/bulk-issue"

# Bob's export contains only West serials
curl -s -H 'X-Actor-Email: bob@west.test' \
  "$BASE/api/certificates/export?search=Alex"
```

Expected: Bob's list and export contain `CERT-W-...` only; the detail request returns `404`; the bulk request returns `404`. The rejected bulk request creates no certificates, audit events, or idempotency row.

To confirm certificate/audit counts did not move:

```bash
sqlite3 data/app.db "select count(*) from certificates where tenant_id=1;"
sqlite3 data/app.db "select count(*) from audit_events where tenant_id=1;"
```

Run those before and after the rejected request.

### A2. Retry safety

Use a fresh key. East Forklift Basics (course 3) has four completed learners and one incomplete learner.

```bash
KEY="a2-demo-$RANDOM"
BODY='{"courseId":3}'

# Sequential retry
curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
  -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
  -d "$BODY" "$BASE/api/certificates/bulk-issue" > /tmp/a2-1.json
curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
  -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
  -d "$BODY" "$BASE/api/certificates/bulk-issue" > /tmp/a2-2.json
cmp /tmp/a2-1.json /tmp/a2-2.json && echo "same logical outcome"

# Concurrent retry (same key, same body)
for i in 1 2 3 4 5 6; do
  curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
    -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
    -d "$BODY" "$BASE/api/certificates/bulk-issue" >> /tmp/a2-concurrent.jsonl &
done
wait
```

Expected first summary: `{"issued":4,"skipped":1,"failed":0,"total":5}` (Alex Lee is skipped as incomplete). All concurrent callers receive the same response. Verify one certificate and one issuance audit per learner:

```bash
sqlite3 data/app.db "select count(*) from certificates where course_id=3;"          # 4
sqlite3 data/app.db "select count(*) from audit_events a join certificates c on c.id=a.certificate_id where c.course_id=3 and a.action='issuance';"  # 4
```

### A3. Idempotency key misuse

Reuse the key from A2 with a different course or payload.

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  -H 'X-Actor-Email: alice@east.test' \
  -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"courseId":1}' "$BASE/api/certificates/bulk-issue"

curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  -H 'X-Actor-Email: alice@east.test' \
  -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"courseId":3,"note":"different payload"}' "$BASE/api/certificates/bulk-issue"
```

Expected: both return `409`; certificate and audit counts are unchanged; the original key/body still returns the original result.

### A4. Learner outcomes

Use a fresh key for East Safety 101 (course 1).

```bash
curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
  -H 'Idempotency-Key: a4-demo' -H 'Content-Type: application/json' \
  -d '{"courseId":1}' "$BASE/api/certificates/bulk-issue" | python3 -m json.tool
```

Expected summary: `3 issued / 3 skipped / 0 failed / 6 total`. Jamie Chen, Priya Patel, and Morgan Wu are `issued`; Alex Lee and Dana Brooks are `skipped` with `already_certified`; Sam Taylor is `skipped` with `incomplete_enrollment`. No certificate is created for Sam.

If you have already run A4, reset the database or use a fresh database to see 3 issued again; on a rerun every learner is already certified.

### A5. DST and tenant-local date

Both Alex Lee certificates share the UTC timestamp `2026-01-10T13:30:00Z`.

```bash
curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/1" | python3 -m json.tool

curl -s -H 'X-Actor-Email: bob@west.test' \
  "$BASE/api/certificates/2" | python3 -m json.tool
```

Expected:

- East: `localIssueDateTime` = `2026-01-11 00:30`, `localIssueDate` = `2026-01-11`
- West: `localIssueDateTime` = `2026-01-10 21:30`, `localIssueDate` = `2026-01-10`

List sorting and CSV use the tenant-local calendar date:

```bash
curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates?search=Alex%20Lee&sort=issueDate&direction=asc"

curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/export?search=Alex%20Lee&sort=issueDate&direction=asc"
# issue_date column is 2026-01-11

curl -s -H 'X-Actor-Email: bob@west.test' \
  "$BASE/api/certificates/export?search=Alex%20Lee&sort=issueDate&direction=asc"
# issue_date column is 2026-01-10
```

### A6. Export growth

Generate 100,000 East certificates. This is an explicit opt-in command and is not part of `./start.sh`.

```bash
.venv/bin/python scripts/generate_100k.py
```

The generator adds a `Scale Test 101` course in East with 100,000 completed learners and certificates, including many equal learner names and local dates to exercise stable ordering. It completes in a few seconds. Use `--reset` to rebuild the scale data:

```bash
.venv/bin/python scripts/generate_100k.py --reset
```

To keep the default dataset untouched, generate into a separate database and start the app against it:

```bash
.venv/bin/python scripts/generate_100k.py --db data/scale.db
DB_PATH=data/scale.db PORT=3001 ./start.sh
```

Then run the exports (using the matching port):

```bash
time curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/export?search=Scale%20Learner&sort=issueDate&direction=asc" \
  -o /tmp/scale-1.csv

time curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/export?search=Scale%20Learner&sort=issueDate&direction=asc" \
  -o /tmp/scale-2.csv

cmp /tmp/scale-1.csv /tmp/scale-2.csv && echo "stable order"
wc -l /tmp/scale-1.csv   # 100001 (header + 100,000 rows)
```

The list must succeed while the export is running:

```bash
curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/export?search=Scale%20Learner&sort=issueDate&direction=asc" \
  -o /tmp/scale-3.csv &

curl -s -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates?search=Scale%20Learner&page=1&pageSize=20&sort=issueDate&direction=asc" \
  | python3 -m json.tool

wait
```

Expected: each export completes well under 60 seconds; both CSVs are byte-identical; the CSV contains exactly 100,000 data rows with the requested order; ties keep the same relative order; the list request returns `200` with `total: 100000` while the export runs.

### A7. Revocation audit

Revoke East certificate 1 twice.

```bash
curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/1/revoke" | python3 -m json.tool

curl -s -X POST -H 'X-Actor-Email: alice@east.test' \
  "$BASE/api/certificates/1/revoke" | python3 -m json.tool
```

Expected: the first response has `"changed": true`, `"status": "revoked"`, and one issuance + one revocation audit event. The repeat has `"changed": false` and still exactly one revocation audit event. The database row count is also one:

```bash
sqlite3 data/app.db \
  "select count(*) from audit_events where certificate_id=1 and action='revocation';"  # 1
```

Reset the database afterwards if you want to rerun earlier scenarios from the default demo data.

## Verification command

```bash
./verify.sh
```

This second command creates a temporary database, generates 100,000 East certificates, starts its own uvicorn process on a free port, and runs 75 checks covering A1–A7 (including concurrent idempotency, cross-tenant rejection, DST dates, and stable 100,000-row exports). It does not touch `data/app.db`.

Expected final line:

```
PASSED: all 75 checks across A1-A7
```

A captured run is stored in `ai/verification-output.txt`.

## Design notes

- **Tenant isolation:** every query is scoped by the tenant derived from the actor. Cross-tenant detail requests return `404`; cross-tenant bulk issue is rejected before any write.
- **Idempotency:** `idempotency_keys` is keyed by `(tenant_id, key)` and stores a canonical request hash plus the full response. The key check, course lookup, per-learner issuance, audit rows, and response storage happen in one `BEGIN IMMEDIATE` transaction. Same payload returns the stored response; different payload returns `409`.
- **Exactly-once audits:** `audit_events` has `UNIQUE(certificate_id, action)`. Issuance and revocation insert their audit event in the same transaction as the status change.
- **Retry safety under concurrency:** a process-wide `WRITE_LOCK` serialises write transactions; concurrent callers of the same key receive the first completed result.
- **Tenant-local dates:** `certificates.local_date` is computed at issuance with `zoneinfo` and the tenant's IANA timezone. List sorting and CSV export use that stored date; detail formats the full local datetime. The trade-off is that changing a tenant's timezone later would require a backfill.
- **Export concurrency:** CSV uses a dedicated read connection and streams in batches while WAL allows the list endpoint to keep reading. ORDER BY always ends with `id ASC` for deterministic equal-key ordering.
- **Frontend:** React with debounced search, sortable headers, pagination, loading/empty/error states, a submit lock during bulk issuance, a revoke confirmation, and CSV export that preserves the current search and sort.

## Known defects and unfinished work

- SQLite plus the in-process `WRITE_LOCK` assumes a single application process. It is not safe to run multiple uvicorn workers or multiple hosts against the same database without moving idempotency locking to the database/queue layer.
- There is no production authentication or authorization; the actor header is deliberately a demo context, as required by the assessment. It must not be used as-is in production.
- Changing a tenant's timezone after issuance does not rewrite historical `local_date` values; there is no backfill tool.
- CSV exports include revoked certificates because the required export columns do not include status and the specification does not ask to filter them.
- Search uses SQLite `LIKE`; `%` and `_` are treated as wildcards rather than escaped literals.
- The 100,000-row generator appends to the selected database; use `--db` or reset the database to keep the default quick-start data separate.
- The UI has API-level automated coverage but no browser-level end-to-end test suite. Visual polish is intentionally modest; correctness of the workflows was prioritised.
- No rate limiting, CSRF protection, notifications, or cloud deployment; these are explicitly out of scope.

## Repository layout

```
app/                 FastAPI app, schema, seed, services, domain helpers
scripts/             A1-A7 verification and 100,000-row generator
web/                 React + Vite admin console
ai/                  AI interaction evidence (sessions, index, decision log, declaration)
start.sh             one-command install/build/seed/serve
verify.sh            A1-A7 verification command
written-answers.md   Section 6 answers, completed by the candidate without AI
```

## AI interaction evidence

The complete native Claude Code session export is under `ai/sessions/`. Start with:

- `ai/session-index.csv` — session metadata and related commits
- `ai/decision-log.md` — material decisions, including an accepted AI suggestion, a rejected AI recommendation, and design trade-offs
- `ai/completeness-declaration.md` — tools used, export limitations, and the Section 6 no-AI confirmation

`CLAUDE.md` and `AGENTS.md` contain the AI instruction files used during the build. They explicitly forbid AI assistance with `written-answers.md`.

### Refreshing the native export

After the final AI interaction (closing the session first is safest), refresh the export and index:

```bash
python3 -I scripts/export_ai_session.py
git add ai/sessions ai/session-index.csv
git commit -m "chore: refresh AI session export"
```

`SUBMISSION.md` contains the final packaging checklist, including the no-AI Section 6 step.
