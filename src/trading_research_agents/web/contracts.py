"""Typed contracts, enums, and error domain for the localhost web workstation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, TypedDict

DEFAULT_WEB_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 8420
SESSION_COOKIE_NAME = "tra_web_session"
SESSION_FILE_NAME = ".web-session.json"


class WebError(RuntimeError):
    """Base failure domain for the localhost web surface."""


class WebAuthError(WebError):
    """Raised when a request fails session token, Host, or Origin validation."""


class WebBindError(WebError):
    """Raised when the requested bind address violates localhost-only policy."""


class WebConfigError(WebError):
    """Raised when strategy.toml or .env validation fails before disk write."""


class WebControlError(WebError):
    """Raised when a safety switch or runner control request is invalid or blocked."""


class RunnerMode(StrEnum):
    """Active execution mode attached to the localhost workstation."""

    IDLE = "idle"
    RUN = "run"
    PAPER = "paper"
    LIVE = "live"


@dataclass(frozen=True)
class WebSession:
    """Metadata describing a running localhost web workstation instance."""

    pid: int
    host: str
    port: int
    url: str
    project_root: Path
    runs_dir: Path
    started_at: str
    mode: RunnerMode

    def to_record(self) -> dict[str, Any]:
        """Serialize session metadata for the local discovery file."""
        return {
            "pid": self.pid,
            "host": self.host,
            "port": self.port,
            "url": self.url,
            "project_root": str(self.project_root),
            "runs_dir": str(self.runs_dir),
            "started_at": self.started_at,
            "mode": self.mode.value,
        }


class HealthPayload(TypedDict):
    """Response contract for GET /api/v1/health."""

    status: str
    version: str
    mode: str
    project_root: str
    runs_dir: str
    host: str
    port: int


class SwitchState(TypedDict):
    """Current disk state of safety switch files."""

    pause_armed: bool
    kill_armed: bool


class DeskSnapshotPayload(TypedDict):
    """Response contract for GET /api/v1/desk/snapshot."""

    at: str
    mode: str
    switches: SwitchState
    decisions: list[dict[str, Any]]
    fills: list[dict[str, Any]]
    usage_summary: dict[str, Any]
    total_cycles: int
    placed: int
    refused: int
    held: int
