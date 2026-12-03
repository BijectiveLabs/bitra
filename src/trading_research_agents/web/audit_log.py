"""Structured JSONL audit log for mutating web workstation operations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

AUDIT_FILE_NAME = "web_audit.jsonl"


def record_web_audit(
    runs_dir: Path,
    *,
    action: str,
    outcome: str,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one structured audit event to `runs/web_audit.jsonl`.

    Precondition: `detail` must never contain plaintext secrets.
    """
    runs_dir.mkdir(parents=True, exist_ok=True)
    entry: dict[str, Any] = {
        "ts_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "action": action,
        "outcome": outcome,
        "detail": detail or {},
    }
    audit_path = runs_dir / AUDIT_FILE_NAME
    with audit_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
    return entry


def read_web_audit(runs_dir: Path, *, limit: int = 50) -> list[dict[str, Any]]:
    """Read up to `limit` most recent web audit events."""
    audit_path = runs_dir / AUDIT_FILE_NAME
    if not audit_path.is_file():
        return []
    try:
        lines = audit_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries: list[dict[str, Any]] = []
    for raw in lines[-max(1, limit) :]:
        text = raw.strip()
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            entries.append(parsed)
    entries.reverse()
    return entries
