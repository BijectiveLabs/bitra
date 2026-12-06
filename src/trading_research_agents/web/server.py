"""Localhost-only web server lifecycle: standalone and auto-attached daemon thread."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import socket
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from trading_research_agents.web.contracts import (
    DEFAULT_WEB_HOST,
    DEFAULT_WEB_PORT,
    SESSION_FILE_NAME,
    RunnerMode,
    WebBindError,
    WebSession,
)

_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def validate_loopback_host(host: str) -> str:
    """Reject non-loopback bind addresses so the workstation never exposes to a network."""
    normalized = host.strip().lower()
    if normalized not in _ALLOWED_HOSTS:
        raise WebBindError(
            f"refusing non-loopback host {host!r}. Only 127.0.0.1, localhost, or ::1 is permitted"
        )
    return normalized


def pick_free_port(host: str, preferred: int = DEFAULT_WEB_PORT) -> int:
    """Return `preferred` when available, otherwise ask the OS for an ephemeral port."""
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    if preferred > 0:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((host, preferred))
                return preferred
            except OSError:
                pass
    with socket.socket(family, socket.SOCK_STREAM) as ephemeral:
        ephemeral.bind((host, 0))
        return int(ephemeral.getsockname()[1])


def _pid_alive(pid: int) -> bool:
    """Check whether a local process ID is still running."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # On Windows, os.kill(pid, 0) sends CTRL_C_EVENT (0) instead of probing liveness.
        import ctypes

        process_query_limited_info = 0x1000
        still_active = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(process_query_limited_info, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) == 0:
                return False
            return bool(exit_code.value == still_active)
        finally:
            kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True


def read_active_session(runs_dir: Path) -> WebSession | None:
    """Return an existing live WebSession for `runs_dir`, or None if stale/absent."""
    session_path = runs_dir / SESSION_FILE_NAME
    if not session_path.is_file():
        return None
    try:
        raw = json.loads(session_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    pid = raw.get("pid")
    if not isinstance(pid, int) or not _pid_alive(pid):
        return None
    try:
        return WebSession(
            pid=pid,
            host=str(raw["host"]),
            port=int(raw["port"]),
            url=str(raw["url"]),
            project_root=Path(str(raw["project_root"])),
            runs_dir=Path(str(raw["runs_dir"])),
            started_at=str(raw["started_at"]),
            mode=RunnerMode(str(raw.get("mode", "idle"))),
        )
    except (KeyError, ValueError):
        return None


def _write_session_file(runs_dir: Path, session: WebSession) -> Path:
    """Persist session discovery metadata with restricted permissions."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    session_path = runs_dir / SESSION_FILE_NAME
    session_path.write_text(
        json.dumps(session.to_record(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with contextlib.suppress(OSError):
        # Windows ACLs may reject POSIX chmod, which is expected and non-fatal.
        os.chmod(session_path, 0o600)
    return session_path


def _remove_session_file(session_path: Path | None) -> None:
    if session_path is not None and session_path.exists():
        with contextlib.suppress(OSError):
            session_path.unlink()


class EmbeddedWebServer:
    """Fail-isolated localhost web server running in a background daemon thread.

    If a standalone `tra web` instance is already alive for the same `runs_dir`, this
    context manager attaches to that existing URL without starting a second server.
    """

    def __init__(
        self,
        project_root: Path,
        runs_dir: Path,
        *,
        host: str = DEFAULT_WEB_HOST,
        port: int = DEFAULT_WEB_PORT,
        mode: RunnerMode = RunnerMode.RUN,
        enabled: bool = True,
    ) -> None:
        self.project_root = project_root.resolve()
        self.runs_dir = runs_dir.resolve()
        self.host = validate_loopback_host(host)
        self.preferred_port = port
        self.mode = mode
        self.enabled = enabled
        self.session: WebSession | None = None
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._session_path: Path | None = None
        self._owns_server = False

    def __enter__(self) -> EmbeddedWebServer:
        if not self.enabled:
            return self
        existing = read_active_session(self.runs_dir)
        if existing is not None:
            self.session = existing
            return self
        try:
            import uvicorn

            from trading_research_agents.web.app import create_app
        except ImportError:
            # Optional `[web]` extra not installed, so trading proceeds without web surface.
            return self

        bound_port = pick_free_port(self.host, self.preferred_port)
        token = secrets.token_urlsafe(32)
        app = create_app(
            self.project_root,
            self.runs_dir,
            token,
            mode=self.mode,
            host=self.host,
            port=bound_port,
        )
        config = uvicorn.Config(
            app,
            host=self.host,
            port=bound_port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)

        thread = threading.Thread(target=server.run, name="tra-web-localhost", daemon=True)
        thread.start()
        self._wait_started(server)

        url = f"http://{self.host}:{bound_port}/?token={token}"
        self.session = WebSession(
            pid=os.getpid(),
            host=self.host,
            port=bound_port,
            url=url,
            project_root=self.project_root,
            runs_dir=self.runs_dir,
            started_at=datetime.now(UTC).isoformat(timespec="seconds"),
            mode=self.mode,
        )
        self._server = server
        self._thread = thread
        self._owns_server = True
        self._session_path = _write_session_file(self.runs_dir, self.session)
        return self

    def _wait_started(self, server: Any, timeout_s: float = 2.0) -> None:
        deadline = time.monotonic() + timeout_s
        while not getattr(server, "started", False) and time.monotonic() < deadline:
            time.sleep(0.02)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._owns_server:
            return
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        _remove_session_file(self._session_path)


def run_web_server(
    project_root: Path,
    runs_dir: Path,
    *,
    host: str = DEFAULT_WEB_HOST,
    port: int = DEFAULT_WEB_PORT,
    mode: RunnerMode = RunnerMode.IDLE,
) -> int:
    """Run the standalone localhost workstation server in the foreground."""
    try:
        import uvicorn

        from trading_research_agents.web.app import create_app
    except ImportError as exc:
        from trading_research_agents.web.contracts import WebError

        raise WebError("the web workstation requires the [web] extra (starlette, uvicorn)") from exc

    safe_host = validate_loopback_host(host)
    bound_port = pick_free_port(safe_host, port)
    token = secrets.token_urlsafe(32)
    resolved_root = project_root.resolve()
    resolved_runs = runs_dir.resolve()
    url = f"http://{safe_host}:{bound_port}/?token={token}"

    session = WebSession(
        pid=os.getpid(),
        host=safe_host,
        port=bound_port,
        url=url,
        project_root=resolved_root,
        runs_dir=resolved_runs,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
        mode=mode,
    )
    session_path = _write_session_file(resolved_runs, session)
    print(f"tra web: {url}", flush=True)
    print(f"tra web: reading {resolved_runs} (localhost only, Ctrl-C to stop)", file=sys.stderr)

    app = create_app(
        resolved_root,
        resolved_runs,
        token,
        mode=mode,
        host=safe_host,
        port=bound_port,
    )
    try:
        uvicorn.run(app, host=safe_host, port=bound_port, log_level="warning", access_log=False)
    finally:
        _remove_session_file(session_path)
    return 0
