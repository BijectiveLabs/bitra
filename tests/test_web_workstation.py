"""Tests for the Phase 1 localhost-only TRA web workstation."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from trading_research_agents.cli.parser import build_parser
from trading_research_agents.web import (
    EmbeddedWebServer,
    RunnerMode,
    WebBindError,
    read_active_session,
    validate_loopback_host,
)
from trading_research_agents.web.app import create_app
from trading_research_agents.web.contracts import SESSION_COOKIE_NAME, SESSION_FILE_NAME
from trading_research_agents.web.state_reader import read_desk_snapshot


def test_validate_loopback_host_accepts_loopback_and_rejects_public() -> None:
    assert validate_loopback_host("127.0.0.1") == "127.0.0.1"
    assert validate_loopback_host("localhost") == "localhost"
    assert validate_loopback_host("::1") == "::1"
    with pytest.raises(WebBindError):
        validate_loopback_host("0.0.0.0")  # noqa: S104
    with pytest.raises(WebBindError):
        validate_loopback_host("192.168.1.10")


def test_security_middleware_enforces_host_origin_and_token(tmp_path: Path) -> None:
    token = "test-secret-token-value"  # noqa: S105
    app = create_app(tmp_path, tmp_path / "runs", token, mode=RunnerMode.PAPER)
    client = TestClient(app, base_url="http://127.0.0.1:8420")

    assert client.get("/api/v1/health").status_code == 401
    assert client.get("/api/v1/health", headers={"Host": "evil.com:8420"}).status_code == 403
    assert (
        client.post(
            "/api/v1/health",
            headers={
                "Host": "127.0.0.1:8420",
                "Origin": "https://evil.com",
                "Authorization": f"Bearer {token}",
            },
        ).status_code
        == 403
    )

    ok = client.get("/api/v1/health", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json()["mode"] == "paper"
    assert ok.json()["host"] == "127.0.0.1"

    login = client.get(f"/?token={token}", follow_redirects=False)
    assert login.status_code == 302
    assert SESSION_COOKIE_NAME in login.cookies


def test_read_desk_snapshot_reads_records_and_skips_corrupt_lines(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    cycles_dir = runs_dir / "cycles" / "2026-12-03T10-00-00Z"
    cycles_dir.mkdir(parents=True)
    (cycles_dir / "cycle.json").write_text(
        json.dumps(
            {
                "cycle_id": "2026-12-03T10-00-00Z",
                "instrument": "BTCUSDT",
                "placed": {"sent": True, "side": "buy", "size": "0.01", "venue": "bybit"},
            }
        ),
        encoding="utf-8",
    )
    (runs_dir / "fills.jsonl").write_text(
        '{"instrument": "BTCUSDT", "qty": "0.01"}\n{corrupt-half-written\n',
        encoding="utf-8",
    )
    (runs_dir / "usage.jsonl").write_text(
        json.dumps({"total_tokens": 1200, "cost_usd": 0.004}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "PAUSE").write_text("manual pause\n", encoding="utf-8")

    snap = read_desk_snapshot(tmp_path, runs_dir, mode=RunnerMode.RUN)
    assert snap["mode"] == "run"
    assert snap["switches"]["pause_armed"] is True
    assert snap["switches"]["kill_armed"] is False
    assert snap["total_cycles"] == 1
    assert snap["placed"] == 1
    assert len(snap["fills"]) == 1
    assert snap["usage_summary"]["total_tokens"] == 1200


def test_embedded_web_server_starts_serves_and_cleans_session(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    with EmbeddedWebServer(tmp_path, runs_dir, port=0, mode=RunnerMode.PAPER) as web:
        assert web.session is not None
        assert web.session.host == "127.0.0.1"
        assert (runs_dir / SESSION_FILE_NAME).is_file()

        token = web.session.url.split("token=")[1]
        base = f"http://{web.session.host}:{web.session.port}"
        resp = httpx.get(
            f"{base}/api/v1/health",
            headers={"Authorization": f"Bearer {token}"},
            timeout=2.0,
            trust_env=False,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["mode"] == "paper"

    assert not (runs_dir / SESSION_FILE_NAME).exists()


def test_embedded_web_server_attaches_to_existing_live_session(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir(parents=True)
    existing_url = "http://127.0.0.1:8999/?token=existing"
    (runs_dir / SESSION_FILE_NAME).write_text(
        json.dumps(
            {
                "pid": os.getpid(),
                "host": "127.0.0.1",
                "port": 8999,
                "url": existing_url,
                "project_root": str(tmp_path),
                "runs_dir": str(runs_dir),
                "started_at": "2026-12-03T10:00:00+00:00",
                "mode": "idle",
            }
        ),
        encoding="utf-8",
    )
    active = read_active_session(runs_dir)
    assert active is not None
    assert active.url == existing_url

    with EmbeddedWebServer(tmp_path, runs_dir, port=0, mode=RunnerMode.RUN) as web:
        assert web.session is not None
        assert web.session.url == existing_url
    # Attaching must not remove a session owned by another server.
    assert (runs_dir / SESSION_FILE_NAME).is_file()


def test_cli_parser_supports_web_and_runner_web_flags() -> None:
    parser = build_parser()
    web_args = parser.parse_args(["web", "--port", "8500"])
    assert web_args.group == "web"
    assert web_args.port == 8500

    run_args = parser.parse_args(["run", "--no-web", "--web-port", "8501"])
    assert run_args.no_web is True
    assert run_args.web_port == 8501

    paper_args = parser.parse_args(["paper", "--no-web"])
    assert paper_args.no_web is True


def test_key_vault_write_only_and_never_exposes_plaintext(tmp_path: Path) -> None:
    token = "phase2-token"  # noqa: S105
    app = create_app(tmp_path, tmp_path / "runs", token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")
    headers = {"Authorization": f"Bearer {token}"}

    secret_val = "sk-super-secret-value-999"  # noqa: S105
    put_ok = client.put(
        "/api/v1/keys",
        headers=headers,
        json={"key": "OPENAI_API_KEY", "value": secret_val},
    )
    assert put_ok.status_code == 200
    body = put_ok.json()
    assert body["key"] == "OPENAI_API_KEY"
    assert body["present"] is True
    assert len(body["fingerprint"]) == 8
    assert secret_val not in put_ok.text

    status = client.get("/api/v1/keys", headers=headers)
    assert status.status_code == 200
    assert secret_val not in status.text
    llm_providers = status.json()["llm_providers"]
    assert len(llm_providers) >= 5
    assert any(
        p["name"] == "typesafe" and p["key_env"] == "TYPESAFE_API_KEY" for p in llm_providers
    )
    venues = status.json()["venues"]
    assert len(venues) >= 5
    assert venues[0]["name"] == "bybit"
    assert venues[0]["integrated"] is True
    assert venues[1]["name"] == "binance"
    assert venues[1]["integrated"] is True

    batch_resp = client.put(
        "/api/v1/keys/batch",
        headers=headers,
        json={
            "keys": [
                {"key": "BYBIT_API_KEY", "value": "bybit-k-12345678"},
                {"key": "BYBIT_API_SECRET", "value": "bybit-s-12345678"},
            ]
        },
    )
    assert batch_resp.status_code == 200
    assert len(batch_resp.json()["updated"]) == 2
    assert "bybit-k-12345678" not in batch_resp.text

    audit = client.get("/api/v1/audit", headers=headers)
    assert audit.status_code == 200
    assert secret_val not in audit.text
    assert len(audit.json()["entries"]) >= 1

    bad_key = client.put(
        "/api/v1/keys",
        headers=headers,
        json={"key": "invalid-key", "value": "abc"},
    )
    assert bad_key.status_code == 400

    bad_val = client.put(
        "/api/v1/keys",
        headers=headers,
        json={"key": "OPENAI_API_KEY", "value": "abc\nINJECTED=1"},
    )
    assert bad_val.status_code == 400


def test_config_manager_validates_before_writing_disk(tmp_path: Path) -> None:
    token = "phase2-token"  # noqa: S105
    app = create_app(tmp_path, tmp_path / "runs", token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")
    headers = {"Authorization": f"Bearer {token}"}

    existing_path = tmp_path / "strategy.toml"
    existing_path.write_text("# original\n", encoding="utf-8")

    bad_put = client.put(
        "/api/v1/config",
        headers=headers,
        json={"raw_toml": "[run]\ninstrument = 'BTCUSDT'\n"},
    )
    assert bad_put.status_code == 400
    assert existing_path.read_text(encoding="utf-8") == "# original\n"

    valid_toml = (
        "[strategy]\n"
        'agent = "structure_lead"\n\n'
        "[exit]\n"
        "stop_frac = 0.01\n"
        "take_profit_frac = 0.02\n"
        "timeout_bars = 60\n"
        'mechanism_bound = "The dislocation resolves within four hours."\n'
        "slip_bps = 5.0\n\n"
        "[run]\n"
        'instrument = "BTCUSDT"\n'
        'venue_key = "bybit/taker-taker"\n'
        "bar_interval_s = 60\n"
        "size = 0.01\n"
        "spread_cost_bps = 3.0\n"
        "equity = 10000\n"
        "latency_ms = 6\n"
        "slippage_bps = 1.0\n"
        "settlement_interval_s = 28800\n\n"
        "[controls]\n"
        "max_risk_per_trade_bps = 50\n"
        "max_position = 0.05\n"
        "max_orders_per_minute = 6\n"
        "daily_loss_limit_bps = 300\n\n"
        "[agents]\n"
        'provider = "deepseek"\n'
        'model = "deepseek-chat"\n'
        'mechanism = "test mechanism"\n'
    )
    good_put = client.put("/api/v1/config", headers=headers, json={"raw_toml": valid_toml})
    assert good_put.status_code == 200, good_put.text
    assert good_put.json()["valid"] is True
    assert (tmp_path / "strategy.toml.bak").read_text(encoding="utf-8") == "# original\n"


def test_safety_switches_require_confirmation_for_kill(tmp_path: Path) -> None:
    token = "phase2-token"  # noqa: S105
    app = create_app(tmp_path, tmp_path / "runs", token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")
    headers = {"Authorization": f"Bearer {token}"}

    pause_on = client.post(
        "/api/v1/controls/pause",
        headers=headers,
        json={"active": True, "reason": "maintenance"},
    )
    assert pause_on.status_code == 200
    assert pause_on.json()["pause_armed"] is True
    assert (tmp_path / "PAUSE").is_file()

    pause_off = client.post("/api/v1/controls/pause", headers=headers, json={"active": False})
    assert pause_off.status_code == 200
    assert pause_off.json()["pause_armed"] is False

    kill_denied = client.post(
        "/api/v1/controls/kill",
        headers=headers,
        json={"active": True, "confirm_phrase": "wrong"},
    )
    assert kill_denied.status_code == 400
    assert not (tmp_path / "KILL").exists()

    kill_ok = client.post(
        "/api/v1/controls/kill",
        headers=headers,
        json={"active": True, "confirm_phrase": "ARM KILL SWITCH"},
    )
    assert kill_ok.status_code == 200
    assert kill_ok.json()["kill_armed"] is True
    assert (tmp_path / "KILL").is_file()


def test_static_workstation_assets_require_auth_and_serve_cleanly(tmp_path: Path) -> None:
    token = "static-token"  # noqa: S105
    app = create_app(tmp_path, tmp_path / "runs", token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")

    assert client.get("/static/workstation.css").status_code == 401

    headers = {"Authorization": f"Bearer {token}"}
    home = client.get("/", headers=headers)
    assert home.status_code == 200
    assert "/static/workstation.css" in home.text
    assert "/static/workstation.js" in home.text

    for asset in (
        "workstation.css",
        "workstation.js",
        "flow.js",
        "charts.js",
        "bijective-icon-light.svg",
        "vendor/lightweight-charts.js",
    ):
        resp = client.get(f"/static/{asset}", headers=headers)
        assert resp.status_code == 200, asset


def test_portfolio_and_agents_endpoints_return_structured_state(tmp_path: Path) -> None:
    token = "port-agents-token"  # noqa: S105
    runs_dir = tmp_path / "runs"
    cycles_dir = runs_dir / "cycles" / "2026-12-03T12-00-00Z-BTCUSDT"
    cycles_dir.mkdir(parents=True)
    (cycles_dir / "cycle.json").write_text(
        json.dumps(
            {
                "cycle_id": "2026-12-03T12-00-00Z-BTCUSDT",
                "instrument": "BTCUSDT",
                "held": False,
                "data": {"values": {"ohlcv": {"age_s": 1.0}}},
                "analyst": {"setup": "breakout", "target": "long", "confidence": 0.72},
                "placed": {"sent": True, "side": "buy", "size": "0.01", "venue": "bybit"},
                "tokens": 450,
            }
        ),
        encoding="utf-8",
    )
    app = create_app(tmp_path, runs_dir, token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")
    headers = {"Authorization": f"Bearer {token}"}

    port_resp = client.get("/api/v1/portfolio", headers=headers)
    assert port_resp.status_code == 200
    port_data = port_resp.json()
    assert port_data["performance"]["total_cycles"] == 1
    assert port_data["performance"]["placed_trades"] == 1

    agents_resp = client.get("/api/v1/agents", headers=headers)
    assert agents_resp.status_code == 200
    agents_data = agents_resp.json()
    assert agents_data["latest"]["cycle_id"] == "2026-12-03T12-00-00Z-BTCUSDT"
    assert len(agents_data["latest"]["lifecycle"]) == 5


def test_mutations_blocked_while_trading_active_and_notify_restart(tmp_path: Path) -> None:
    token = "guard-token"  # noqa: S105
    headers = {"Authorization": f"Bearer {token}"}

    active_app = create_app(tmp_path, tmp_path / "runs", token, mode=RunnerMode.PAPER)
    active_client = TestClient(active_app, base_url="http://127.0.0.1:8420")

    assert (
        active_client.put(
            "/api/v1/config", headers=headers, json={"raw_toml": "[run]\n"}
        ).status_code
        == 409
    )
    assert (
        active_client.put(
            "/api/v1/keys", headers=headers, json={"key": "OPENAI_API_KEY", "value": "sk-12345678"}
        ).status_code
        == 409
    )
    assert (
        active_client.put(
            "/api/v1/keys/batch",
            headers=headers,
            json={"keys": [{"key": "OPENAI_API_KEY", "value": "sk-12345678"}]},
        ).status_code
        == 409
    )

    idle_app = create_app(tmp_path, tmp_path / "runs", token, mode=RunnerMode.IDLE)
    idle_client = TestClient(idle_app, base_url="http://127.0.0.1:8420")
    ok_resp = idle_client.put(
        "/api/v1/keys",
        headers=headers,
        json={"key": "OPENAI_API_KEY", "value": "sk-12345678"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["restart_required"] is True
    assert "Restart" in ok_resp.json()["notice"]


def test_runner_preflight_and_start_enforce_mode_prerequisites(tmp_path: Path) -> None:
    token = "preflight-token"  # noqa: S105
    headers = {"Authorization": f"Bearer {token}"}
    app = create_app(tmp_path, tmp_path / "runs", token)
    client = TestClient(app, base_url="http://127.0.0.1:8420")

    pre_live = client.get("/api/v1/runner/preflight?mode=live", headers=headers)
    assert pre_live.status_code == 200
    assert pre_live.json()["ready"] is False
    assert len(pre_live.json()["issues"]) >= 1

    start_live = client.post("/api/v1/runner/start", headers=headers, json={"mode": "live"})
    assert start_live.status_code == 400
    assert "error" in start_live.json()

    home = client.get("/", headers=headers)
    assert home.status_code == 200
    assert "runner-mode-select" in home.text
    assert "btn-runner-start" in home.text
    assert "toast-stack" in home.text
    assert 'data-mode="ybar"' in home.text
    assert 'data-mode="xbar"' in home.text

    # Valid strategy.toml with deepseek agent, but missing DEEPSEEK_API_KEY in .env.
    (tmp_path / "strategy.toml").write_text(
        '[strategy]\nagent = "structure_lead"\n\n'
        "[exit]\nstop_frac = 0.01\ntake_profit_frac = 0.02\ntimeout_bars = 60\n"
        'mechanism_bound = "The dislocation resolves within four hours."\nslip_bps = 5.0\n\n'
        '[run]\ninstrument = "BTCUSDT"\nvenue_key = "bybit/taker-taker"\n'
        "bar_interval_s = 60\nsize = 0.01\nspread_cost_bps = 3.0\nequity = 10000\n"
        "latency_ms = 6\nslippage_bps = 1.0\nsettlement_interval_s = 28800\n\n"
        "[controls]\nmax_risk_per_trade_bps = 50\nmax_position = 0.05\n"
        "max_orders_per_minute = 6\ndaily_loss_limit_bps = 300\n\n"
        '[agents]\nprovider = "deepseek"\nmodel = "deepseek-chat"\n'
        'mechanism = "test mechanism"\nmagnitude_bps = 20\n',
        encoding="utf-8",
    )
    pre_run = client.get("/api/v1/runner/preflight?mode=run", headers=headers)
    assert pre_run.status_code == 200
    assert pre_run.json()["ready"] is False
    assert any("deepseek" in issue.lower() for issue in pre_run.json()["issues"])


def test_supervisor_reconnects_to_detached_daemon_and_stops_cleanly(tmp_path: Path) -> None:
    import subprocess
    import sys

    from trading_research_agents.web.process_supervisor import (
        RUNNER_LOCK_FILE,
        RUNNER_LOG_FILE,
        ProcessSupervisor,
    )

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir(parents=True)
    log_path = runs_dir / RUNNER_LOG_FILE
    log_path.write_text("daemon started\ncycle 1 ok\n", encoding="utf-8")

    # Spawn a detached dummy process simulating a trading daemon started before `tra web` opened.
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        (runs_dir / RUNNER_LOCK_FILE).write_text(
            json.dumps({"pid": proc.pid, "mode": "paper", "started_at": "2026-12-03T12:00:00Z"}),
            encoding="utf-8",
        )
        # New ProcessSupervisor instance (e.g. after `tra web` restarts) must reconnect to it.
        sup = ProcessSupervisor(tmp_path, runs_dir)
        st = sup.status()
        assert st["running"] is True
        assert st["pid"] == proc.pid
        assert st["mode"] == "paper"
        assert st["detached"] is True
        assert "cycle 1 ok" in st["logs"]

        stopped = sup.stop()
        assert stopped["running"] is False
        assert not (runs_dir / RUNNER_LOCK_FILE).exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
