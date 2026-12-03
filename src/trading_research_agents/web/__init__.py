"""Localhost web workstation package for TRA."""

from __future__ import annotations

from typing import Any

from trading_research_agents.web.contracts import (
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    RunnerMode,
    WebAuthError,
    WebBindError,
    WebConfigError,
    WebControlError,
    WebError,
    WebSession,
)

__all__ = [
    "DEFAULT_WEB_HOST",
    "DEFAULT_WEB_PORT",
    "EmbeddedWebServer",
    "RunnerMode",
    "WebAuthError",
    "WebBindError",
    "WebConfigError",
    "WebControlError",
    "WebError",
    "WebSession",
    "pick_free_port",
    "read_active_session",
    "run_web_server",
    "validate_loopback_host",
]


def __getattr__(name: str) -> Any:
    """Lazy-load server symbols so base CLI commands never require `[web]` dependencies."""
    if name in {
        "EmbeddedWebServer",
        "pick_free_port",
        "read_active_session",
        "run_web_server",
        "validate_loopback_host",
    }:
        from trading_research_agents.web import server

        return getattr(server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
