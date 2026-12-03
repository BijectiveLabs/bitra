"""Write-only / masked-read key vault supporting all LLM providers and exchange venues."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from pathlib import Path
from typing import Any

from trading_research_agents.data import archive_venues
from trading_research_agents.extras import install_hint
from trading_research_agents.llm.providers import (
    UnknownProviderError,
    provider,
    providers,
    typesafe,
)
from trading_research_agents.trading import ConfigError, load_strategy_config
from trading_research_agents.trading.venues import (
    UnknownLiveVenueError,
    live_venue,
    live_venues,
)
from trading_research_agents.web.contracts import WebConfigError

_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_.]{1,63}$")
_MIN_SECRET = 8
_REDACTED = "<redacted>"


def fingerprint(value: str) -> str:
    """Return 8 hex characters of SHA-256 so two keys can be told apart without reading either."""
    if not value:
        return ""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


def _scrub(text: str, secrets: list[str]) -> str:
    out = text
    for secret in secrets:
        if secret and len(secret) >= _MIN_SECRET:
            out = out.replace(secret, _REDACTED)
    return out


def read_project_env(project_root: Path) -> dict[str, str]:
    """Read `.env` beside `strategy.toml` merged with process environment (process wins)."""
    merged: dict[str, str] = {}
    env_path = project_root / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, val = stripped.partition("=")
            k = key.strip()
            v = val.strip().strip('"').strip("'")
            if k:
                merged[k] = v
    merged.update(os.environ)
    return merged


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
    """Return all registered live venues, sorting TRA archive-integrated venues first."""
    integrated = set(archive_venues())
    items: list[dict[str, Any]] = []
    for name in sorted(
        live_venues(),
        key=lambda n: (0 if n in integrated else 1, n),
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
                "integrated": name in integrated,
                "env_keys": keys,
                "present_keys": [k for k in keys if env.get(k)],
                "fingerprints": {k: fingerprint(env.get(k, "")) for k in keys if env.get(k)},
            }
        )
    return items


def _provider_credential(
    name: str, why: str, base_url: str | None, env: dict[str, str], *, verify: bool
) -> dict[str, Any]:
    try:
        p = provider(name)
    except UnknownProviderError as exc:
        return {
            "what": f"LLM {name} ({why})",
            "env": [],
            "present": [],
            "missing": [],
            "fingerprints": [],
            "installed": False,
            "verified": str(exc),
            "ready": False,
            "verdict": str(exc),
        }
    key_env = p.key_env
    names = [key_env] if key_env else []
    present = [n for n in names if env.get(n)]
    missing = [n for n in names if not env.get(n)]
    fps = [fingerprint(env[n]) for n in present]
    verified: str | None = None
    if verify and p.installed and not missing and p.verify is not None:
        raw = p.verify(None, base_url)
        verified = _scrub(raw, [env[n] for n in present])

    ready = not missing and p.installed and (verified in (None, ""))
    if missing:
        verdict = f"{', '.join(missing)} is not set"
    elif not p.installed:
        mod, extra = p.needs
        verdict = f"the {mod} SDK is not installed; {install_hint(extra)}"
    elif verified is None:
        verdict = "set, not verified"
    elif verified == "":
        verdict = "verified"
    else:
        verdict = verified

    at = f" at {base_url}" if base_url else ""
    return {
        "what": f"LLM {name}{at} ({why})",
        "env": names,
        "present": present,
        "missing": missing,
        "fingerprints": fps,
        "installed": p.installed,
        "verified": verified,
        "ready": ready,
        "verdict": verdict,
    }


def read_key_status(project_root: Path, *, probe: bool = False) -> dict[str, Any]:
    """Inspect credential readiness without ever returning plaintext secret values."""
    env = read_project_env(project_root)
    config_path = project_root / "strategy.toml"
    cfg = None
    if config_path.is_file():
        with contextlib.suppress(ConfigError, OSError, ValueError):
            cfg = load_strategy_config(config_path)

    rows: list[dict[str, Any]] = []
    if cfg is not None and cfg.agents is not None:
        rows.append(
            _provider_credential(
                cfg.agents.provider, "[agents].provider", cfg.agents.base_url, env, verify=probe
            )
        )
        for fb in cfg.agents.fallback:
            fb_name = fb.partition(":")[0]
            rows.append(_provider_credential(fb_name, "[agents].fallback", None, env, verify=probe))
    else:
        for name in sorted(providers()):
            p = provider(name)
            if p.key_env and env.get(p.key_env):
                rows.append(
                    _provider_credential(name, "configured in .env", None, env, verify=probe)
                )

    if cfg is not None and cfg.live is not None and cfg.live.venue in set(live_venues()):
        v_cls = live_venue(cfg.live.venue)
        v_keys = list(getattr(v_cls, "env_keys", ()))
        present = [k for k in v_keys if env.get(k)]
        missing = [k for k in v_keys if not env.get(k)]
        rows.append(
            {
                "what": f"Exchange {cfg.live.venue} ({cfg.live.environment})",
                "env": v_keys,
                "present": present,
                "missing": missing,
                "fingerprints": [fingerprint(env[k]) for k in present],
                "installed": True,
                "verified": None,
                "ready": not missing,
                "verdict": f"{', '.join(missing)} is not set" if missing else "set, not verified",
            }
        )

    return {
        "ready": all(bool(r["ready"]) for r in rows),
        "credentials": rows,
        "llm_providers": _all_llm_providers(env),
        "venues": _all_venues(env),
    }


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
