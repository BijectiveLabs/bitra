"""Async Server-Sent Events (SSE) stream for live desk telemetry."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from starlette.requests import Request

from trading_research_agents.web.contracts import RunnerMode
from trading_research_agents.web.state_reader import read_desk_snapshot


def _watch_fingerprint(project_root: Path, runs_dir: Path) -> tuple[int, int, bool, bool]:
    """Compute a cheap mtime-based fingerprint to avoid redundant snapshot serialization."""
    latest_mtime = 0
    file_count = 0
    if runs_dir.is_dir():
        for candidate in runs_dir.rglob("*.json*"):
            try:
                stat = candidate.stat()
            except OSError:
                continue
            file_count += 1
            if stat.st_mtime_ns > latest_mtime:
                latest_mtime = stat.st_mtime_ns
    pause_armed = (project_root / "PAUSE").exists()
    kill_armed = (project_root / "KILL").exists()
    return (file_count, latest_mtime, pause_armed, kill_armed)


async def desk_event_stream(
    request: Request,
    project_root: Path,
    runs_dir: Path,
    *,
    mode: RunnerMode = RunnerMode.IDLE,
    poll_interval_s: float = 0.4,
    heartbeat_every_s: float = 15.0,
) -> AsyncIterator[str]:
    """Yield SSE-formatted snapshot frames whenever desk records or switches change."""
    last_fp: tuple[int, int, bool, bool] | None = None
    elapsed_since_beat = 0.0

    while not await request.is_disconnected():
        current_fp = _watch_fingerprint(project_root, runs_dir)
        if current_fp != last_fp:
            snapshot = read_desk_snapshot(project_root, runs_dir, mode=mode)
            payload = json.dumps(snapshot, sort_keys=True, default=str)
            yield f"event: snapshot\ndata: {payload}\n\n"
            last_fp = current_fp
            elapsed_since_beat = 0.0
        elif elapsed_since_beat >= heartbeat_every_s:
            yield "event: heartbeat\ndata: {}\n\n"
            elapsed_since_beat = 0.0

        await asyncio.sleep(poll_interval_s)
        elapsed_since_beat += poll_interval_s
