"""Read-only agent lifecycle and reasoning telemetry reader from cycle records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from trading_research_agents.web.state_reader import _read_jsonl_tail


def _latest_cycle_files(cycles_dir: Path, limit: int = 12) -> list[Path]:
    """Return newest `cycle.json` files sorted descending by directory name."""
    if not cycles_dir.is_dir():
        return []
    candidates = [
        p / "cycle.json"
        for p in cycles_dir.iterdir()
        if p.is_dir() and (p / "cycle.json").is_file()
    ]
    candidates.sort(key=lambda p: p.parent.name, reverse=True)
    return candidates[:limit]


def _extract_lifecycle_steps(row: dict[str, Any]) -> list[dict[str, str]]:
    """Derive CLI-equivalent lifecycle step statuses from one cycle.json record."""
    data_ok = bool((row.get("data") or {}).get("values"))
    analyst = row.get("analyst")
    reviewers = row.get("reviewers")
    risk = row.get("risk")
    placed = row.get("placed") or {}
    held = bool(row.get("held"))
    refusals = row.get("refusals") or []

    steps = [
        {
            "step": "data",
            "status": "done" if data_ok else "refused",
            "summary": f"{len((row.get('data') or {}).get('values') or {})} feeds",
        },
        {
            "step": "structure_lead",
            "status": "held" if held else ("done" if analyst else "skipped"),
            "summary": str(
                (analyst or {}).get("setup") or (analyst or {}).get("target") or "no proposal"
            ),
        },
        {
            "step": "reviewers",
            "status": "done" if reviewers else "skipped",
            "summary": "evaluated" if reviewers else "not run",
        },
        {
            "step": "risk_gate",
            "status": "done" if risk else ("refused" if refusals else "pending"),
            "summary": str(refusals[0])[:60] if refusals else "cleared",
        },
        {
            "step": "execution",
            "status": "done" if placed.get("sent") else ("refused" if refusals else "skipped"),
            "summary": f"{placed.get('side', '')} {placed.get('size', '')}".strip() or "no order",
        },
    ]
    return steps


def read_agents_state(runs_dir: Path, *, limit: int = 12) -> dict[str, Any]:
    """Read recent agent cycles, lifecycle stages, and per-role LLM usage."""
    cycles_dir = runs_dir / "cycles" if (runs_dir / "cycles").is_dir() else runs_dir
    cycle_paths = _latest_cycle_files(cycles_dir, limit=limit)

    cycles: list[dict[str, Any]] = []
    for path in cycle_paths:
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(row, dict):
            continue
        analyst = row.get("analyst") or {}
        cycles.append(
            {
                "cycle_id": str(row.get("cycle_id") or path.parent.name),
                "instrument": str(row.get("instrument") or ""),
                "held": bool(row.get("held")),
                "stopped_by": row.get("stopped_by"),
                "refusals": list(row.get("refusals") or []),
                "analyst": {
                    "setup": analyst.get("setup"),
                    "target": analyst.get("target"),
                    "confidence": analyst.get("confidence"),
                    "thesis": analyst.get("thesis"),
                },
                "agents_meta": row.get("agents") or {},
                "tokens": row.get("tokens", 0),
                "lifecycle": _extract_lifecycle_steps(row),
            }
        )

    usage_rows = _read_jsonl_tail(runs_dir / "usage.jsonl", limit=200)
    by_role: dict[str, dict[str, Any]] = {}
    for u in usage_rows:
        role = str(u.get("role") or "unknown")
        bucket = by_role.setdefault(role, {"role": role, "calls": 0, "tokens": 0, "cost_usd": 0.0})
        bucket["calls"] += 1
        tok = u.get("total_tokens")
        if isinstance(tok, int):
            bucket["tokens"] += tok
        cost = u.get("cost_usd")
        if isinstance(cost, (int, float)):
            bucket["cost_usd"] = round(bucket["cost_usd"] + float(cost), 6)

    return {
        "latest": cycles[0] if cycles else None,
        "cycles": cycles,
        "usage_by_role": sorted(by_role.values(), key=lambda x: x["tokens"], reverse=True),
    }
