"""Fail-closed strategy.toml reader and validator-before-write manager."""

from __future__ import annotations

import contextlib
import os
import tomllib
from pathlib import Path
from typing import Any

from trading_research_agents.trading import ConfigError, ControlError, load_strategy_config
from trading_research_agents.web.contracts import WebConfigError


def _summarize_config(config_path: Path) -> tuple[bool, str | None, dict[str, Any]]:
    """Validate `config_path` via `load_strategy_config` and return a safe summary."""
    try:
        cfg = load_strategy_config(config_path)
    except (ConfigError, ControlError, tomllib.TOMLDecodeError, OSError, ValueError) as exc:
        return False, str(exc), {}

    summary: dict[str, Any] = {
        "instrument": cfg.run.instrument,
        "venue_key": cfg.run.venue_key,
        "bar_interval_s": cfg.run.bar_interval_s,
        "equity": str(cfg.run.equity) if cfg.run.equity is not None else None,
        "max_risk_per_trade_bps": str(cfg.limits.max_risk_per_trade_bps),
        "daily_loss_limit_bps": str(cfg.limits.daily_loss_limit_bps),
        "has_agents": cfg.agents is not None,
        "has_live": cfg.live is not None,
    }
    return True, None, summary


def read_strategy_toml(project_root: Path) -> dict[str, Any]:
    """Read `strategy.toml` content and its validation status."""
    config_path = project_root / "strategy.toml"
    if not config_path.is_file():
        return {
            "exists": False,
            "valid": False,
            "error": "strategy.toml not found",
            "raw_toml": "",
            "summary": {},
        }
    raw_toml = config_path.read_text(encoding="utf-8")
    valid, error, summary = _summarize_config(config_path)
    return {
        "exists": True,
        "valid": valid,
        "error": error,
        "raw_toml": raw_toml,
        "summary": summary,
    }


def write_strategy_toml(project_root: Path, raw_toml: str) -> dict[str, Any]:
    """Validate `raw_toml` with `load_strategy_config()` before atomically replacing disk."""
    if not raw_toml.strip():
        raise WebConfigError("strategy.toml content must not be empty")

    config_path = project_root / "strategy.toml"
    tmp_path = project_root / "strategy.toml.tmp"
    tmp_path.write_text(raw_toml, encoding="utf-8")
    try:
        valid, error, summary = _summarize_config(tmp_path)
        if not valid:
            raise WebConfigError(error or "invalid strategy.toml")
        if config_path.is_file():
            backup_path = project_root / "strategy.toml.bak"
            backup_path.write_text(config_path.read_text(encoding="utf-8"), encoding="utf-8")
        os.replace(tmp_path, config_path)
    finally:
        if tmp_path.exists():
            with contextlib.suppress(OSError):
                tmp_path.unlink()

    return {
        "exists": True,
        "valid": True,
        "error": None,
        "summary": summary,
    }
