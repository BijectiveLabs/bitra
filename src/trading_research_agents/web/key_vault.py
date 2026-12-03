"""Write-only / masked-read key vault supporting all LLM providers and exchange venues."""

from __future__ import annotations

import contextlib
import os
import re
from pathlib import Path
from typing import Any

from trading_research_agents.cli.common import _environment, _has_live_plugin
from trading_research_agents.cli.credentials import (
    Credential,
    Readiness,
    endpoints_in_play,
    fingerprint,
    provider_row,
    venue_row,
)
from trading_research_agents.llm.providers import (
    UnknownProviderError,
    provider,
    providers,
    typesafe,
)
from trading_research_agents.trading import ConfigError, ControlError, load_strategy_config
from trading_research_agents.trading.venues import (
    UnknownLiveVenueError,
    live_venue,
    live_venues,
)
from trading_research_agents.web.contracts import WebConfigError

_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_.]{1,63}$")
_INTEGRATED_VENUES_ORDER = (
    "bybit",
    "binance",
    "okx",
    "hyperliquid",
    "bitget",
    "gate",
    "bingx",
    "deribit",
    "polymarket",
    "alpaca",
)
_INTEGRATED_RANK = {name: idx for idx, name in enumerate(_INTEGRATED_VENUES_ORDER)}


def _all_llm_providers(env: dict[str, str]) -> list[dict[str, Any]]:
    """Return all registered LLM providers and their key status (no secrets)."""
    items: list[dict[str, Any]] = []
    for name in sorted(providers()):
        try:
            p = provider(name)
        except UnknownProviderError:
            continue
        key_env = p.key_env or ""
        present = bool(key_env and env.get(key_env))
        items.append(
            {
                "name": name,
                "key_env": key_env,
                "present": present,
                "fingerprint": fingerprint(env.get(key_env, "")) if present else "",
                "installed": p.installed,
            }
        )
    ts_key = typesafe.KEY_ENV
    ts_present = bool(env.get(ts_key))
    items.append(
        {
            "name": typesafe.NAME,
            "label": "TYPESAFE (Jev typed judge)",
            "key_env": ts_key,
            "present": ts_present,
            "fingerprint": fingerprint(env.get(ts_key, "")) if ts_present else "",
            "installed": True,
        }
    )
    items.sort(key=lambda item: str(item["name"]))
    return items


def _all_venues(env: dict[str, str]) -> list[dict[str, Any]]:
    """Return all registered live venues and their required env_keys status (no secrets)."""
    items: list[dict[str, Any]] = []
    for name in sorted(
        live_venues(),
        key=lambda n: (0 if n in _INTEGRATED_RANK else 1, _INTEGRATED_RANK.get(n, 999), n),
    ):
        try:
            v = live_venue(name)
        except (UnknownLiveVenueError, ImportError, ValueError):
            continue
        keys = list(getattr(v, "env_keys", ()))
        if not keys:
            continue
        items.append(
            {
                "name": name,
                "integrated": name in _INTEGRATED_RANK,
                "env_keys": keys,
                "present_keys": [k for k in keys if env.get(k)],
                "fingerprints": {k: fingerprint(env.get(k, "")) for k in keys if env.get(k)},
            }
        )
    return items


def read_key_status(project_root: Path, *, probe: bool = False) -> dict[str, Any]:
    """Inspect credential readiness without ever returning plaintext secret values."""
    env = dict(_environment(None, beside=project_root))
    config_path = project_root / "strategy.toml"
    cfg = None
    if config_path.is_file():
        with contextlib.suppress(ConfigError, ControlError, OSError, ValueError):
            cfg = load_strategy_config(config_path)

    out = Readiness()
    wanted: list[tuple[str, str, str | None]] = []
    if cfg is not None and cfg.agents is not None:
        wanted = endpoints_in_play(cfg.agents)
    else:
        for name in providers():
            p = provider(name)
            if p.key_env and env.get(p.key_env):
                wanted.append((name, "configured in .env", None))

    for name, why, base_url in wanted:
        try:
            p = provider(name)
        except UnknownProviderError as exc:
            out.rows.append(Credential(what=f"LLM {name} ({why})", env=(), verified=str(exc)))
            continue
        at = f" at {base_url}" if base_url else ""
        out.rows.append(
            provider_row(p, env, label=f"LLM {name}{at} ({why})", verify=probe, base_url=base_url)
        )

    if cfg is not None and cfg.live is not None and _has_live_plugin(cfg.live.venue):
        venue = live_venue(cfg.live.venue)
        out.rows.append(
            venue_row(
                venue,
                env,
                label=f"Exchange {cfg.live.venue} ({cfg.live.environment})",
                preflight=None,
            )
        )

    payload = out.record()
    payload["llm_providers"] = _all_llm_providers(env)
    payload["venues"] = _all_venues(env)
    return payload


def update_env_key(project_root: Path, key_name: str, value: str) -> dict[str, Any]:
    """Atomically write or rotate one key in `.env` with 0600 permissions.

    Postcondition: never returns the plaintext value.
    """
    cleaned_key = key_name.strip()
    if not _ENV_KEY_RE.match(cleaned_key):
        raise WebConfigError(f"invalid key name {key_name!r}. Must match ^[A-Z][A-Z0-9_.]{{1,63}}$")
    if any(ch in value for ch in ("\r", "\n", "\x00")):
        raise WebConfigError("secret value must not contain newlines or null bytes")

    env_path = project_root / ".env"
    existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    new_lines: list[str] = []
    replaced = False
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.partition("=")[0].strip()
            if k == cleaned_key:
                if value:
                    new_lines.append(f"{cleaned_key}={value}")
                replaced = True
                continue
        new_lines.append(line)

    if not replaced and value:
        new_lines.append(f"{cleaned_key}={value}")

    tmp_path = project_root / ".env.tmp"
    content = "\n".join(new_lines) + ("\n" if new_lines else "")
    tmp_path.write_text(content, encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, env_path)
    with contextlib.suppress(OSError):
        os.chmod(env_path, 0o600)

    if value:
        os.environ[cleaned_key] = value
    else:
        os.environ.pop(cleaned_key, None)

    return {
        "key": cleaned_key,
        "present": bool(value),
        "fingerprint": fingerprint(value),
    }
