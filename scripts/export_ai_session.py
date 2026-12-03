#!/usr/bin/env python3
"""Copy native Claude Code JSONL transcripts into ai/sessions/ and rebuild the index.

Run this after the final AI interaction (closing the session is safest). It only
uses the Python standard library and reads Claude Code's local transcript store.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROJECTS = Path.home() / ".claude" / "projects"
PURPOSE = "Planning, implementation, verification, and documentation for the certificate admin console"


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def inspect_session(path: Path) -> dict:
    session_id = path.stem
    started = ended = None
    models: set[str] = set()
    line_count = 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            line_count += 1
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            session_id = entry.get("sessionId") or session_id
            timestamp = parse_time(entry.get("timestamp"))
            if timestamp is not None:
                started = timestamp if started is None or timestamp < started else started
                ended = timestamp if ended is None or timestamp > ended else ended
            model = entry.get("message", {}).get("model") if isinstance(entry.get("message"), dict) else None
            if model:
                models.add(str(model))

    if started is None or ended is None:
        fallback = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        started = started or fallback
        ended = ended or fallback

    return {
        "session_id": session_id,
        "path": path,
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ended_at": ended.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "models": sorted(models) or ["unknown"],
        "lines": line_count,
    }


def related_commits() -> str:
    try:
        result = subprocess.run(
            ["git", "log", "--format=%h", "-n", "8"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return ";".join(result.stdout.split())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--projects", default=str(DEFAULT_PROJECTS), help="Claude Code projects directory")
    parser.add_argument("--session-id", action="append", default=[], help="Limit to this session ID")
    parser.add_argument("--purpose", default=PURPOSE)
    args = parser.parse_args()

    projects = Path(args.projects).expanduser()
    if not projects.exists():
        print(f"Claude Code projects directory not found: {projects}", file=sys.stderr)
        return 1

    candidates: list[Path] = []
    for project_dir in projects.iterdir():
        if not project_dir.is_dir():
            continue
        name = project_dir.name.lower()
        if "agenttest" not in name and "interviewproject" not in name:
            continue
        candidates.extend(project_dir.glob("*.jsonl"))

    if args.session_id:
        wanted = set(args.session_id)
        candidates = [path for path in candidates if path.stem in wanted]
    if not candidates:
        print("No matching Claude Code sessions found.", file=sys.stderr)
        return 1

    sessions = [inspect_session(path) for path in candidates]
    deduped: dict[str, dict] = {}
    for session in sessions:
        current = deduped.get(session["session_id"])
        if current is None or session["lines"] > current["lines"]:
            deduped[session["session_id"]] = session
    ordered = sorted(deduped.values(), key=lambda item: item["started_at"])

    out_dir = ROOT / "ai" / "sessions"
    out_dir.mkdir(parents=True, exist_ok=True)
    commits = related_commits()

    rows = []
    for session in ordered:
        destination = out_dir / f"claude-code-{session['session_id']}.jsonl"
        shutil.copyfile(session["path"], destination)
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        rows.append({
            "session_id": session["session_id"],
            "tool": "Claude Code CLI",
            "model": ";".join(session["models"]),
            "started_at": session["started_at"],
            "ended_at": session["ended_at"],
            "export_file": str(destination.relative_to(ROOT)),
            "purpose": args.purpose,
            "related_commits": commits,
        })
        print(
            f"Exported {session['session_id']} -> {destination.relative_to(ROOT)} "
            f"({session['lines']} lines, sha256={digest})"
        )

    index_path = ROOT / "ai" / "session-index.csv"
    with index_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "session_id", "tool", "model", "started_at", "ended_at",
                "export_file", "purpose", "related_commits",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {index_path.relative_to(ROOT)} ({len(rows)} session(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
