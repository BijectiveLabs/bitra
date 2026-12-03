"""Read-only portfolio, connected account status, and trading performance reader."""

from __future__ import annotations

import contextlib
import json
import tomllib
from pathlib import Path
from typing import Any

from trading_research_agents.cli.watch import look
from trading_research_agents.trading import ConfigError, ControlError, load_strategy_config
from trading_research_agents.web.state_reader import _read_jsonl_tail


def _read_ladder_tier(project_root: Path) -> str:
    """Read current promotion ladder tier from ladder.json if present."""
    ladder_path = project_root / "ladder.json"
    if not ladder_path.is_file():
        return "SANDBOX"
    try:
        raw = json.loads(ladder_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "UNKNOWN"
    if isinstance(raw, dict):
        return str(raw.get("tier") or raw.get("current") or "SANDBOX").upper()
    return "SANDBOX"


def read_portfolio_state(
    project_root: Path,
    runs_dir: Path,
    *,
    limit: int = 100,
) -> dict[str, Any]:
    """Build connected account status, declared capital, and performance metrics."""
    config_path = project_root / "strategy.toml"
    account: dict[str, Any] = {
        "venue": "--",
        "environment": "sandbox",
        "instrument": "--",
        "tier": _read_ladder_tier(project_root),
        "declared_equity": None,
        "quote_currency": "USDT",
        "connection_status": "configured",
    }

    if config_path.is_file():
        with contextlib.suppress(
            ConfigError, ControlError, tomllib.TOMLDecodeError, OSError, ValueError
        ):
            cfg = load_strategy_config(config_path)
            venue_name = (
                cfg.live.venue if cfg.live is not None else cfg.run.venue_key.partition("/")[0]
            )
            env_name = cfg.live.environment if cfg.live is not None else cfg.execution.mode
            account["venue"] = venue_name
            account["environment"] = env_name
            account["instrument"] = cfg.run.instrument
            account["declared_equity"] = (
                float(cfg.run.equity) if cfg.run.equity is not None else None
            )

    cycles_dir = runs_dir / "cycles" if (runs_dir / "cycles").is_dir() else runs_dir
    decisions: list[dict[str, Any]] = []
    if cycles_dir.is_dir():
        decisions = list(look(cycles_dir, limit=max(1, limit)).record().get("decisions", []))

    fills = _read_jsonl_tail(runs_dir / "fills.jsonl", limit=limit)
    trades = _read_jsonl_tail(runs_dir / "trades.jsonl", limit=limit)

    placed_bps: list[float] = []
    for row in reversed(decisions):
        if row.get("outcome") == "placed":
            try:
                placed_bps.append(float(row.get("net_bps") or 0.0))
            except ValueError:
                continue

    wins = sum(1 for x in placed_bps if x > 0)
    losses = sum(1 for x in placed_bps if x < 0)
    win_rate = round((wins / len(placed_bps)) * 100.0, 2) if placed_bps else 0.0
    cum_bps = round(sum(placed_bps), 2)

    peak = 0.0
    max_dd = 0.0
    running = 0.0
    equity_series: list[dict[str, Any]] = []
    for idx, row in enumerate(reversed(decisions)):
        val = 0.0
        if row.get("outcome") == "placed":
            with contextlib.suppress(ValueError):
                val = float(row.get("net_bps") or 0.0)
        running += val
        peak = max(peak, running)
        max_dd = max(max_dd, peak - running)
        equity_series.append(
            {
                "index": idx + 1,
                "at": str(row.get("at") or ""),
                "cycle_bps": round(val, 4),
                "cum_bps": round(running, 4),
                "outcome": str(row.get("outcome") or ""),
            }
        )

    return {
        "account": account,
        "performance": {
            "total_cycles": len(decisions),
            "placed_trades": len(placed_bps),
            "wins": wins,
            "losses": losses,
            "win_rate_pct": win_rate,
            "cumulative_net_bps": cum_bps,
            "max_drawdown_bps": round(max_dd, 2),
            "fills_count": len(fills),
            "round_trips_count": len(trades),
        },
        "equity_series": equity_series,
        "fills": fills,
        "trades": trades,
    }
