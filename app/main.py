"""FastAPI application entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from .db import ensure_initialized
from .services import (
    bulk_issue,
    export_csv_stream,
    get_certificate,
    list_certificates,
    list_courses,
    resolve_actor,
    revoke_certificate,
    validate_sort,
)
from .timeutil import now_utc_iso


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_initialized()
    yield


app = FastAPI(title="Certificate Admin Console", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def current_actor(x_actor_email: str | None = Header(default=None, alias="X-Actor-Email")) -> dict:
    return resolve_actor(x_actor_email)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "nowUtc": now_utc_iso()}


@app.get("/api/me")
def me(actor: dict = Depends(current_actor)) -> dict:
    return {
        "email": actor["email"],
        "displayName": actor["display_name"],
        "tenant": {
            "id": actor["tenant_id"],
            "code": actor["tenant_code"],
            "name": actor["tenant_name"],
            "timezone": actor["tenant_timezone"],
        },
    }


@app.get("/api/courses")
def courses(actor: dict = Depends(current_actor)) -> dict:
    return {"items": list_courses(actor)}


@app.get("/api/certificates")
def certificates(
    actor: dict = Depends(current_actor),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    sort: str = Query(default="issueDate"),
    direction: str = Query(default="desc"),
) -> dict:
    return list_certificates(actor, search, page, page_size, sort, direction)


@app.get("/api/certificates/export")
def export_certificates(
    actor: dict = Depends(current_actor),
    search: str | None = Query(default=None),
    sort: str = Query(default="issueDate"),
    direction: str = Query(default="desc"),
) -> StreamingResponse:
    # Validate before the streaming response starts so bad query parameters
    # still produce a normal JSON 400 instead of a partial CSV response.
    validate_sort(sort, direction)
    return StreamingResponse(
        export_csv_stream(actor, search, sort, direction),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="certificates.csv"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/certificates/bulk-issue")
def bulk_issue_certificates(
    actor: dict = Depends(current_actor),
    payload: dict = Body(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    return bulk_issue(actor, payload, idempotency_key)


@app.get("/api/certificates/{certificate_id}")
def certificate_detail(certificate_id: int, actor: dict = Depends(current_actor)) -> dict:
    return get_certificate(actor, certificate_id)


@app.post("/api/certificates/{certificate_id}/revoke")
def revoke(certificate_id: int, actor: dict = Depends(current_actor)) -> dict:
    return revoke_certificate(actor, certificate_id)


DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=str(DIST), html=True), name="web")
else:

    @app.get("/")
    def root() -> dict:
        return {
            "service": "Certificate Admin Console",
            "message": "Frontend not built yet. Run ./start.sh (or npm --prefix web run build).",
            "health": "/api/health",
        }
