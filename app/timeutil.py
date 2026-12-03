"""UTC <-> tenant-local time helpers.

Certificates store the UTC instant (`issued_at_utc`) and the tenant-local
calendar date (`local_date`) computed at issuance.  The stored `local_date`
is what the list sort and CSV export use, so those paths never depend on the
server's own timezone or on a per-row timezone conversion at export time.
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime(UTC_FORMAT)


def parse_utc(value: str) -> datetime:
    return datetime.strptime(value, UTC_FORMAT).replace(tzinfo=timezone.utc)


def to_local(value: str, tz_name: str) -> tuple[str, str]:
    """Return (YYYY-MM-DD, 'YYYY-MM-DD HH:MM') in the tenant's timezone."""
    local = parse_utc(value).astimezone(ZoneInfo(tz_name))
    return local.strftime("%Y-%m-%d"), local.strftime("%Y-%m-%d %H:%M")


def local_date(value: str, tz_name: str) -> str:
    return to_local(value, tz_name)[0]
