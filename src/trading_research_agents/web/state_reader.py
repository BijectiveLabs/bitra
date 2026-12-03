"""Read-only state reader over TRA run artifacts without locks or venue clients."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_research_agents.cli.watch import look
from trading_research_agents.web.contracts import DeskSnapshotPayload, RunnerMode, SwitchState


def _read_jsonl_tail(path: Path, limit: int) -> list[dict[str, Any]]:
    """Read up to `limit` trailing JSON objects, skipping missing or partial lines."""
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for raw in lines[-limit:]:
        text = raw.strip()
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            records.append(parsed)
    return records


def _read_switches(project_root: Path) -> SwitchState:
    """Inspect PAUSE and KILL switch files beside the project root."""
    return {
        "pause_armed": (project_root / "PAUSE").exists(),
        "kill_armed": (project_root / "KILL").exists(),
    }


def _summarize_usage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate token and cost telemetry from recent usage.jsonl entries."""
    total_tokens = 0
    total_cost_usd = 0.0
    calls = len(rows)
    for row in rows:
        tokens = row.get("total_tokens")
        if isinstance(tokens, int):
            total_tokens += tokens
        cost = row.get("cost_usd")
        if isinstance(cost, (int, float)):
            total_cost_usd += float(cost)
    return {
        "calls": calls,
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost_usd, 6),
    }


def _enrich_decisions_from_cycles(
    cycles_dir: Path, decisions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Attach accurate `mid` and `spread_bps` from cycle.json when available."""
    enriched: list[dict[str, Any]] = []
    for row in decisions:
        item = dict(row)
        cycle_id = str(item.get("at") or "")
        cycle_file = cycles_dir / cycle_id / "cycle.json"
        if cycle_file.is_file():
            try:
                raw = json.loads(cycle_file.read_text(encoding="utf-8"))
                seen = raw.get("seen") or {}
                item["mid"] = str(seen.get("mid") or "")
                item["spread_bps"] = str(seen.get("spread_bps") or "")
                item["tokens"] = int(raw.get("tokens") or 0)
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
        enriched.append(item)
    return enriched


def read_desk_snapshot(
    project_root: Path,
    runs_dir: Path,
    *,
    mode: RunnerMode = RunnerMode.IDLE,
    limit: int = 30,
) -> DeskSnapshotPayload:
    """Build a read-only desk snapshot from cycle records, fills, and usage logs."""
    cycles_dir = runs_dir / "cycles" if (runs_dir / "cycles").is_dir() else runs_dir
    desk_record: dict[str, Any] = {}
    if cycles_dir.is_dir():
        desk_record = look(cycles_dir, limit=max(1, limit)).record()

    raw_decisions = list(desk_record.get("decisions", []))
    decisions = (
        _enrich_decisions_from_cycles(cycles_dir, raw_decisions)
        if cycles_dir.is_dir()
        else raw_decisions
    )
    fills = _read_jsonl_tail(runs_dir / "fills.jsonl", limit=limit)
    usage_rows = _read_jsonl_tail(runs_dir / "usage.jsonl", limit=200)

    placed = sum(1 for row in decisions if row.get("outcome") == "placed")
    refused = sum(1 for row in decisions if row.get("outcome") in ("refused", "not placed"))
    held = sum(1 for row in decisions if row.get("outcome") == "held")

    return {
        "at": str(desk_record.get("at") or datetime.now(UTC).isoformat(timespec="seconds")),
        "mode": mode.value,
        "switches": _read_switches(project_root),
        "decisions": decisions,
        "fills": fills,
        "usage_summary": _summarize_usage(usage_rows),
        "total_cycles": len(decisions),
        "placed": placed,
        "refused": refused,
        "held": held,
    }
