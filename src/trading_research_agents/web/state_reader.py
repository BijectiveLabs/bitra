"""Read-only state reader over TRA run artifacts without locks or venue clients."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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


def _first_str(rows: Any) -> str:
    return str(rows[0]) if isinstance(rows, list) and rows else ""


def _decision_from_cycle(row: dict[str, Any]) -> dict[str, Any]:
    """Summarize one cycle.json record into a desk decision row."""
    analyst = row.get("analyst") or {}
    targets = row.get("targets") or {}
    intent = row.get("intent")
    placed = row.get("placed") or {}
    risk = row.get("risk") or {}
    stake = row.get("conviction") or {}
    score = (stake.get("score") or {}).get("score")
    seen = row.get("seen") or {}

    if row.get("held"):
        outcome, detail = "held", _first_str((row.get("trigger") or {}).get("reasons"))
    elif placed.get("sent"):
        outcome = "placed"
        detail = f"{placed.get('side')} {placed.get('size')} on {placed.get('venue')}"
    elif placed.get("refused") or placed.get("error"):
        outcome, detail = "not placed", str(placed.get("refused") or placed.get("error"))
    elif intent is not None:
        outcome, detail = "intent", f"{intent.get('target')} {intent.get('size')}"
    elif row.get("stopped_by"):
        outcome, detail = "stopped", str(row["stopped_by"])
    else:
        outcome, detail = "refused", _first_str(row.get("refusals"))

    return {
        "at": str(row.get("cycle_id", "")),
        "instrument": str(row.get("instrument", "")),
        "setup": str(analyst.get("setup") or ""),
        "target": str(analyst.get("target") or ""),
        "conviction": "" if score is None else str(score),
        "risk_bps": str(risk.get("risk_bps") or ""),
        "net_bps": str(targets.get("net_bps") or "")[:6],
        "outcome": outcome,
        "detail": detail,
        "mid": str(seen.get("mid") or ""),
        "spread_bps": str(seen.get("spread_bps") or ""),
        "tokens": int(row.get("tokens") or 0),
    }


def read_cycle_decisions(cycles_dir: Path, *, limit: int = 30) -> list[dict[str, Any]]:
    """Read up to `limit` newest `cycle.json` files without locks."""
    if not cycles_dir.is_dir():
        return []
    candidates = [
        p / "cycle.json"
        for p in cycles_dir.iterdir()
        if p.is_dir() and (p / "cycle.json").is_file()
    ]
    candidates.sort(key=lambda p: p.parent.name, reverse=True)
    decisions: list[dict[str, Any]] = []
    for path in candidates[: max(1, limit)]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(raw, dict):
            decisions.append(_decision_from_cycle(raw))
    return decisions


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


def read_desk_snapshot(
    project_root: Path,
    runs_dir: Path,
    *,
    mode: RunnerMode = RunnerMode.IDLE,
    limit: int = 30,
) -> DeskSnapshotPayload:
    """Build a read-only desk snapshot from cycle records, fills, and usage logs."""
    cycles_dir = runs_dir / "cycles" if (runs_dir / "cycles").is_dir() else runs_dir
    decisions = read_cycle_decisions(cycles_dir, limit=limit)
    fills = _read_jsonl_tail(runs_dir / "fills.jsonl", limit=limit)
    usage_rows = _read_jsonl_tail(runs_dir / "usage.jsonl", limit=200)

    placed = sum(1 for row in decisions if row.get("outcome") == "placed")
    refused = sum(1 for row in decisions if row.get("outcome") in ("refused", "not placed"))
    held = sum(1 for row in decisions if row.get("outcome") == "held")

    at = decisions[0]["at"] if decisions else datetime.now(UTC).isoformat(timespec="seconds")
    return {
        "at": str(at),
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
