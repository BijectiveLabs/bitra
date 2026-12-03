"""Safety switch controller, mode preflight, and detached runner supervisor."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_research_agents.cli.common import _environment, _has_live_plugin
from trading_research_agents.cli.credentials import endpoints_in_play, provider_row
from trading_research_agents.llm.providers import UnknownProviderError, provider
from trading_research_agents.trading import (
    ConfigError,
    ControlError,
    Ladder,
    Tier,
    load_strategy_config,
)
from trading_research_agents.trading.venues import live_venue
from trading_research_agents.web.contracts import RunnerMode, WebControlError
from trading_research_agents.web.server import _pid_alive

KILL_CONFIRM_PHRASE = "ARM KILL SWITCH"
RUNNER_LOCK_FILE = ".tra-runner.lock"
RUNNER_LOG_FILE = "runner.log"


def read_runner_lock(runs_dir: Path) -> dict[str, Any] | None:
    """Return active runner lock metadata if the recorded PID is still alive."""
    lock_path = runs_dir / RUNNER_LOCK_FILE
    if not lock_path.is_file():
        return None
    try:
        raw = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    pid = raw.get("pid")
    if isinstance(pid, int) and _pid_alive(pid):
        return raw
    with contextlib.suppress(OSError):
        lock_path.unlink()
    return None


def is_external_runner_active(runs_dir: Path) -> bool:
    """Return True if a runner lockfile exists for a live PID."""
    return read_runner_lock(runs_dir) is not None


def preflight_runner_mode(project_root: Path, mode: RunnerMode) -> dict[str, Any]:
    """Validate whether `project_root` satisfies all prerequisites for `mode`.

    Postcondition: returns `{mode, ready, issues}` without mutating disk or calling venues.
    """
    if mode is RunnerMode.IDLE:
        return {"mode": mode.value, "ready": False, "issues": ["select run, paper, or live mode"]}

    issues: list[str] = []
    config_path = project_root / "strategy.toml"
    if not config_path.is_file():
        issues.append("strategy.toml not found in project root")
        return {"mode": mode.value, "ready": False, "issues": issues}

    try:
        cfg = load_strategy_config(config_path)
    except (ConfigError, ControlError, OSError, ValueError) as exc:
        issues.append(f"strategy.toml invalid: {exc}")
        return {"mode": mode.value, "ready": False, "issues": issues}

    env = _environment(None, beside=project_root)

    if cfg.agents is not None:
        for name, why, base_url in endpoints_in_play(cfg.agents):
            try:
                p = provider(name)
            except UnknownProviderError:
                issues.append(f"unknown LLM provider {name!r} in {why}")
                continue
            row = provider_row(p, env, label=why, verify=False, base_url=base_url)
            if not row.ready:
                issues.append(f"{name} ({why}): {row.verdict}")

    if mode is RunnerMode.RUN:
        if cfg.agents is None and cfg.rule is None:
            issues.append("run mode requires [agents] or [strategy] rule in strategy.toml")
        elif cfg.agents is not None and cfg.agents.magnitude_bps is None:
            issues.append("run mode requires [agents].magnitude_bps in strategy.toml")
        if cfg.execution.mode == "venue":
            exec_venue = cfg.execution.venue or cfg.run.venue_key.partition("/")[0]
            if _has_live_plugin(exec_venue):
                v_cls = live_venue(exec_venue)
                missing_exec = [k for k in getattr(v_cls, "env_keys", ()) if not env.get(k)]
                if missing_exec:
                    issues.append(
                        f"venue mode requires .env keys for {exec_venue}: {', '.join(missing_exec)}"
                    )

    if mode is RunnerMode.PAPER:
        try:
            cfg.run.fixed_size()
        except ConfigError as exc:
            issues.append(str(exc))

    if mode is RunnerMode.LIVE:
        if cfg.live is None or cfg.canary is None:
            issues.append("live mode requires both [live] and [canary] tables in strategy.toml")
        else:
            if not _has_live_plugin(cfg.live.venue):
                issues.append(f"live venue plugin {cfg.live.venue!r} is not available")
            else:
                venue_cls = live_venue(cfg.live.venue)
                missing = [k for k in getattr(venue_cls, "env_keys", ()) if not env.get(k)]
                if missing:
                    issues.append(f"missing live venue keys in .env: {', '.join(missing)}")
            ladder_path = project_root / "ladder.json"
            tier = Ladder(ladder_path, live_available=True).tier if ladder_path.is_file() else None
            if tier is not Tier.CANARY:
                cur = tier.name if tier is not None else "NONE"
                issues.append(f"live mode requires ladder.json at CANARY tier (current: {cur})")

    return {"mode": mode.value, "ready": len(issues) == 0, "issues": issues}


def _resolve_switch_path(project_root: Path, kind: str) -> Path:
    """Resolve `PAUSE` or `KILL` file path from strategy.toml or project default."""
    config_path = project_root / "strategy.toml"
    default_name = "PAUSE" if kind == "pause" else "KILL"
    if config_path.is_file():
        with contextlib.suppress(ConfigError, ControlError, OSError, ValueError):
            cfg = load_strategy_config(config_path)
            declared = cfg.pause_switch if kind == "pause" else cfg.kill_switch
            if declared is not None:
                return declared if declared.is_absolute() else project_root / declared
    return project_root / default_name


def set_pause_switch(
    project_root: Path, *, active: bool, reason: str = "set from localhost web"
) -> dict[str, Any]:
    """Arm or lift the PAUSE switch file."""
    switch = _resolve_switch_path(project_root, "pause")
    if active:
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        switch.write_text(f"{reason.strip() or 'set from web'} at {stamp}\n", encoding="utf-8")
    elif switch.exists():
        switch.unlink()
    return {"switch": str(switch), "pause_armed": switch.exists()}


def set_kill_switch(
    project_root: Path,
    *,
    active: bool,
    reason: str = "armed from localhost web",
    confirm_phrase: str = "",
) -> dict[str, Any]:
    """Arm or disarm the KILL switch. Arming requires exact confirmation phrase."""
    switch = _resolve_switch_path(project_root, "kill")
    if active:
        if confirm_phrase != KILL_CONFIRM_PHRASE:
            raise WebControlError(
                f"arming kill switch requires confirm_phrase={KILL_CONFIRM_PHRASE!r}"
            )
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        switch.write_text(f"{reason.strip() or 'armed from web'} at {stamp}\n", encoding="utf-8")
    elif switch.exists():
        switch.unlink()
    return {"switch": str(switch), "kill_armed": switch.exists()}


def _read_tail_lines(path: Path, limit: int = 200) -> list[str]:
    if not path.is_file():
        return []
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    except OSError:
        return []


def _terminate_pid(pid: int) -> None:
    """Terminate a detached runner PID across POSIX and Windows."""
    if os.name == "nt":
        import ctypes

        process_terminate = 0x0001
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(process_terminate, False, pid)
        if handle:
            try:
                kernel32.TerminateProcess(handle, 0)
            finally:
                kernel32.CloseHandle(handle)
        return
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGINT)
    deadline = time.monotonic() + 4.0
    while _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if _pid_alive(pid):
        with contextlib.suppress(OSError):
            sigkill = int(getattr(signal, "SIGKILL", signal.SIGTERM))
            os.kill(pid, sigkill)


class ProcessSupervisor:
    """Manage at most one detached `tra` daemon per project directory.

    The spawned trading process is detached from the web server session and logs to
    `runs/runner.log`, so closing or restarting `tra web` or a terminal does not stop it.
    """

    def __init__(self, project_root: Path, runs_dir: Path) -> None:
        self._project_root = project_root.resolve()
        self._runs_dir = runs_dir.resolve()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None

    def _lock_path(self) -> Path:
        return self._runs_dir / RUNNER_LOCK_FILE

    def _log_path(self) -> Path:
        return self._runs_dir / RUNNER_LOG_FILE

    def status(self) -> dict[str, Any]:
        """Return active daemon status (including reconnected external PIDs) and log tail."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is not None:
                self._proc = None
            lock_data = read_runner_lock(self._runs_dir)
            running = lock_data is not None
            return {
                "running": running,
                "pid": lock_data["pid"] if lock_data is not None else None,
                "mode": lock_data.get("mode", RunnerMode.IDLE.value)
                if lock_data is not None
                else RunnerMode.IDLE.value,
                "started_at": lock_data.get("started_at") if lock_data is not None else None,
                "detached": True,
                "logs": _read_tail_lines(self._log_path(), limit=200),
            }

    def start(self, mode: RunnerMode) -> dict[str, Any]:
        """Start a detached `tra` runner (`run`, `paper`, or `live`) with `--no-web`."""
        if mode is RunnerMode.IDLE:
            raise WebControlError("cannot start runner in idle mode")

        with self._lock:
            existing = read_runner_lock(self._runs_dir)
            if existing is not None:
                raise WebControlError(
                    f"runner already active in {str(existing.get('mode', '')).upper()} mode "
                    f"(pid={existing.get('pid')}); stop trading before switching modes"
                )

        check = preflight_runner_mode(self._project_root, mode)
        if not check["ready"]:
            raise WebControlError("; ".join(check["issues"]))

        subcmd = ["run", "--every", "60s"] if mode is RunnerMode.RUN else [mode.value]
        cmd = [
            sys.executable,
            "-m",
            "trading_research_agents.cli.main",
            *subcmd,
            "--no-web",
        ]

        with self._lock:
            if read_runner_lock(self._runs_dir) is not None:
                raise WebControlError("runner already active")
            self._runs_dir.mkdir(parents=True, exist_ok=True)
            log_file = self._log_path().open("a", encoding="utf-8")
            kwargs: dict[str, Any] = {
                "cwd": str(self._project_root),
                "stdin": subprocess.DEVNULL,
                "stdout": log_file,
                "stderr": subprocess.STDOUT,
            }
            if os.name == "nt":
                detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                kwargs["creationflags"] = detached | new_group
            else:
                kwargs["start_new_session"] = True

            try:
                proc = subprocess.Popen(cmd, **kwargs)  # noqa: S603
            finally:
                log_file.close()

            self._proc = proc
            started_at = datetime.now(UTC).isoformat(timespec="seconds")
            self._lock_path().write_text(
                json.dumps(
                    {
                        "pid": proc.pid,
                        "mode": mode.value,
                        "started_at": started_at,
                        "log_file": str(self._log_path()),
                    }
                ),
                encoding="utf-8",
            )
        return self.status()

    def stop(self) -> dict[str, Any]:
        """Stop the active runner daemon (even if started before `tra web` restarted)."""
        with self._lock:
            lock_data = read_runner_lock(self._runs_dir)
            if lock_data is None:
                raise WebControlError("no active runner to stop")
            pid = int(lock_data["pid"])
            _terminate_pid(pid)
            self._proc = None
            lock_path = self._lock_path()
            if lock_path.exists():
                with contextlib.suppress(OSError):
                    lock_path.unlink()
        return self.status()
