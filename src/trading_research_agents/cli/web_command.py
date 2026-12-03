"""`tra web`: start the localhost-only trading workstation server."""

from __future__ import annotations

import argparse
from pathlib import Path

from trading_research_agents.web.contracts import DEFAULT_WEB_HOST, DEFAULT_WEB_PORT, RunnerMode


def web_command(args: argparse.Namespace) -> int:
    """Serve the localhost web workstation for the configured project directory."""
    from trading_research_agents.web.server import run_web_server

    config_path: Path = args.config
    project_root = config_path.resolve().parent
    runs_dir: Path = args.out if args.out is not None else project_root / "runs"
    return run_web_server(
        project_root,
        runs_dir,
        host=str(args.host or DEFAULT_WEB_HOST),
        port=int(args.port or DEFAULT_WEB_PORT),
        mode=RunnerMode.IDLE,
    )
