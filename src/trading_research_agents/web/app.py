"""Starlette ASGI application for the localhost TRA workstation."""

from __future__ import annotations

import hmac
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp

from trading_research_agents import __version__
from trading_research_agents.web.agents_reader import read_agents_state
from trading_research_agents.web.audit_log import read_web_audit, record_web_audit
from trading_research_agents.web.config_manager import read_strategy_toml, write_strategy_toml
from trading_research_agents.web.contracts import (
    SESSION_COOKIE_NAME,
    HealthPayload,
    RunnerMode,
    WebConfigError,
    WebControlError,
)
from trading_research_agents.web.key_vault import read_key_status, update_env_key
from trading_research_agents.web.portfolio_reader import read_portfolio_state
from trading_research_agents.web.process_supervisor import (
    ProcessSupervisor,
    is_external_runner_active,
    preflight_runner_mode,
    set_kill_switch,
    set_pause_switch,
)
from trading_research_agents.web.state_reader import read_desk_snapshot
from trading_research_agents.web.stream import desk_event_stream

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _is_loopback_host_header(host_header: str) -> bool:
    """Verify the HTTP Host header names a loopback address to block DNS rebinding."""
    if not host_header:
        return False
    hostname = host_header.split(":")[0].strip().lower()
    if host_header.startswith("[::1]"):
        hostname = "[::1]"
    return hostname in _LOOPBACK_HOSTS


def _is_loopback_origin(origin_header: str) -> bool:
    """Verify Origin on mutating requests points to loopback to prevent CSRF."""
    if not origin_header:
        return True
    parsed = urlparse(origin_header)
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _tokens_match(candidate: str | None, expected: str) -> bool:
    """Constant-time token comparison."""
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def _extract_token(request: Request) -> str | None:
    """Read session token from cookie, Authorization Bearer header, or query param."""
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return request.query_params.get("token")


class LocalhostSecurityMiddleware(BaseHTTPMiddleware):
    """Enforce loopback Host/Origin headers and session token authentication."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        super().__init__(app)
        self._token = token

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host_header = request.headers.get("host", "")
        if not _is_loopback_host_header(host_header):
            return JSONResponse({"error": "forbidden host"}, status_code=403)

        if request.method in _MUTATING_METHODS:
            origin = request.headers.get("origin", "")
            if not _is_loopback_origin(origin):
                return JSONResponse({"error": "forbidden origin"}, status_code=403)

        query_token = request.query_params.get("token")
        if request.url.path == "/" and _tokens_match(query_token, self._token):
            response = RedirectResponse(url="/", status_code=302)
            response.set_cookie(
                key=SESSION_COOKIE_NAME,
                value=self._token,
                httponly=True,
                samesite="strict",
                path="/",
            )
            return response

        candidate = _extract_token(request)
        if not _tokens_match(candidate, self._token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)

        return await call_next(request)


_PHASE1_WORKSTATION_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>TRA Workstation (Localhost)</title>
<style>
  :root {
    --bg: #0b0e14; --pane: #11161f; --hdr: #161d29; --bdr: #232a38;
    --fg: #e2e8f0; --muted: #7c8798; --ok: #10b981; --warn: #f59e0b; --err: #ef4444;
  }
  * { box-sizing: border-box; border-radius: 0; }
  html, body {
    margin: 0; padding: 0; height: 100%; background: var(--bg); color: var(--fg);
    font-family: Inter, system-ui, -apple-system, sans-serif; font-size: 12px;
  }
  .grid {
    display: grid; height: 100vh;
    grid-template-rows: 1fr 22px;
    grid-template-columns: 220px 1fr;
  }
  .rail {
    border-right: 1px solid var(--bdr); background: var(--pane);
    display: flex; flex-direction: column;
  }
  .main { display: flex; flex-direction: column; background: var(--bg); overflow: hidden; }
  .hdr {
    background: var(--hdr); border-bottom: 1px solid var(--bdr); padding: 5px 8px;
    font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted);
    display: flex; justify-content: space-between;
  }
  .kv {
    padding: 8px; border-bottom: 1px solid var(--bdr);
    font-family: ui-monospace, monospace; font-variant-numeric: tabular-nums;
  }
  .row { display: flex; justify-content: space-between; padding: 2px 0; }
  table {
    width: 100%; border-collapse: collapse;
    font-family: ui-monospace, monospace; font-variant-numeric: tabular-nums;
  }
  th, td {
    text-align: left; padding: 4px 8px;
    border-bottom: 1px solid var(--bdr); white-space: nowrap;
  }
  th {
    color: var(--muted); font-size: 11px; text-transform: uppercase; background: var(--pane);
  }
  .num { text-align: right; }
  .status {
    grid-column: 1 / -1; background: var(--hdr); border-top: 1px solid var(--bdr);
    display: flex; align-items: center; justify-content: space-between; padding: 0 8px;
    font-family: ui-monospace, monospace; font-size: 11px; font-variant-numeric: tabular-nums;
  }
  .ok { color: var(--ok); } .warn { color: var(--warn); } .err { color: var(--err); }
</style>
</head>
<body>
<div class="grid">
  <aside class="rail">
    <div class="hdr"><span>Desk Telemetry</span><span id="mode">IDLE</span></div>
    <div class="kv">
      <div class="row"><span>CYCLES</span><span id="cycles">0</span></div>
      <div class="row"><span>PLACED</span><span id="placed" class="ok">0</span></div>
      <div class="row"><span>HELD</span><span id="held" class="warn">0</span></div>
      <div class="row"><span>REFUSED</span><span id="refused" class="err">0</span></div>
      <div class="row"><span>PAUSE</span><span id="pause">OFF</span></div>
      <div class="row"><span>KILL</span><span id="kill">DISARMED</span></div>
    </div>
  </aside>
  <main class="main">
    <div class="hdr"><span>Cycle Decisions (Live SSE)</span><span id="updated">--</span></div>
    <div style="overflow:auto; flex:1;">
      <table>
        <thead>
          <tr>
            <th>Time</th><th>Instrument</th><th>Outcome</th><th>Setup</th>
            <th class="num">Conv</th><th class="num">Risk bps</th>
            <th class="num">Net bps</th><th>Detail</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </main>
  <footer class="status">
    <span id="conn">LOCALHOST ONLY | SSE: CONNECTING</span>
    <span id="clock">--</span>
  </footer>
</div>
<script>
const es = new EventSource('/api/v1/desk/stream');
es.addEventListener('open', () => {
  document.getElementById('conn').textContent = 'LOCALHOST ONLY | SSE: CONNECTED';
});
es.addEventListener('error', () => {
  document.getElementById('conn').textContent = 'LOCALHOST ONLY | SSE: RECONNECTING';
});
es.addEventListener('snapshot', (ev) => {
  const s = JSON.parse(ev.data);
  document.getElementById('mode').textContent = (s.mode || 'idle').toUpperCase();
  document.getElementById('cycles').textContent = s.total_cycles;
  document.getElementById('placed').textContent = s.placed;
  document.getElementById('held').textContent = s.held;
  document.getElementById('refused').textContent = s.refused;
  document.getElementById('pause').textContent = s.switches.pause_armed ? 'ON' : 'OFF';
  document.getElementById('kill').textContent = s.switches.kill_armed ? 'ARMED' : 'DISARMED';
  document.getElementById('updated').textContent = s.at;
  document.getElementById('clock').textContent = 'UTC ' + new Date().toISOString().slice(11, 19);
  const tbody = document.getElementById('tbody');
  tbody.innerHTML = '';
  for (const d of (s.decisions || [])) {
    const tr = document.createElement('tr');
    const cls = d.outcome === 'placed' ? 'ok' : (d.outcome === 'held' ? 'warn' : 'err');
    const cells = [
      [d.at || '', ''],
      [d.instrument || '', ''],
      [d.outcome || '', cls],
      [d.setup || '', ''],
      [d.conviction || '', 'num'],
      [d.risk_bps || '', 'num'],
      [d.net_bps || '', 'num'],
      [d.detail || '', '']
    ];
    for (const [val, c] of cells) {
      const td = document.createElement('td');
      td.textContent = val;
      if (c) td.className = c;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
});
</script>
</body>
</html>
"""


async def _read_json_dict(request: Request) -> dict[str, Any]:
    """Parse a JSON object body, raising WebConfigError on invalid input."""
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise WebConfigError(f"invalid JSON body: {exc}") from exc
    if not isinstance(body, dict):
        raise WebConfigError("JSON body must be an object")
    return body


def create_app(
    project_root: Path,
    runs_dir: Path,
    token: str,
    *,
    mode: RunnerMode = RunnerMode.IDLE,
    host: str = "127.0.0.1",
    port: int = 8420,
    supervisor: ProcessSupervisor | None = None,
) -> Starlette:
    """Create the Starlette ASGI app bound to one project root and session token."""
    proc_supervisor = supervisor or ProcessSupervisor(project_root, runs_dir)

    def _trading_active() -> bool:
        if mode is not RunnerMode.IDLE:
            return True
        if bool(proc_supervisor.status().get("running")):
            return True
        return is_external_runner_active(runs_dir)

    async def index(_request: Request) -> Response:
        static_index = Path(__file__).resolve().parent / "static" / "index.html"
        if static_index.is_file():
            return HTMLResponse(static_index.read_text(encoding="utf-8"))
        return HTMLResponse(_PHASE1_WORKSTATION_HTML)

    async def health(_request: Request) -> JSONResponse:
        payload: HealthPayload = {
            "status": "ok",
            "version": __version__,
            "mode": mode.value,
            "project_root": str(project_root),
            "runs_dir": str(runs_dir),
            "host": host,
            "port": port,
        }
        return JSONResponse(payload)

    async def snapshot(_request: Request) -> JSONResponse:
        data = read_desk_snapshot(project_root, runs_dir, mode=mode)
        return JSONResponse(data)

    async def stream(request: Request) -> StreamingResponse:
        return StreamingResponse(
            desk_event_stream(request, project_root, runs_dir, mode=mode),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def keys_status(_request: Request) -> JSONResponse:
        return JSONResponse(read_key_status(project_root, probe=False))

    async def keys_verify(_request: Request) -> JSONResponse:
        result = read_key_status(project_root, probe=True)
        record_web_audit(
            runs_dir,
            action="key.verify",
            outcome="ok" if result.get("ready") else "incomplete",
        )
        return JSONResponse(result)

    async def keys_update(request: Request) -> JSONResponse:
        if _trading_active():
            msg = "Trading is active. Stop trading before modifying keys, then restart."
            record_web_audit(
                runs_dir, action="key.update", outcome="refused", detail={"error": msg}
            )
            return JSONResponse({"error": msg}, status_code=409)
        try:
            body = await _read_json_dict(request)
            key_name = str(body.get("key") or "")
            value = str(body.get("value") or "")
            result = update_env_key(project_root, key_name, value)
        except WebConfigError as exc:
            record_web_audit(
                runs_dir, action="key.update", outcome="refused", detail={"error": str(exc)}
            )
            return JSONResponse({"error": str(exc)}, status_code=400)
        record_web_audit(
            runs_dir,
            action="key.update",
            outcome="ok",
            detail={"key": result["key"], "fingerprint": result["fingerprint"]},
        )
        result["restart_required"] = True
        result["notice"] = "Saved atomically. Restart the trading runner to apply."
        return JSONResponse(result)

    async def keys_batch_update(request: Request) -> JSONResponse:
        if _trading_active():
            msg = "Trading is active. Stop trading before modifying keys, then restart."
            record_web_audit(runs_dir, action="key.batch", outcome="refused", detail={"error": msg})
            return JSONResponse({"error": msg}, status_code=409)
        try:
            body = await _read_json_dict(request)
            items = body.get("keys")
            if not isinstance(items, list) or not items:
                raise WebConfigError("keys must be a non-empty list of {key, value}")
            results: list[dict[str, Any]] = []
            for entry in items:
                if not isinstance(entry, dict):
                    raise WebConfigError("each key entry must be an object")
                k_name = str(entry.get("key") or "")
                k_val = str(entry.get("value") or "")
                if k_val:
                    results.append(update_env_key(project_root, k_name, k_val))
        except WebConfigError as exc:
            record_web_audit(
                runs_dir, action="key.batch", outcome="refused", detail={"error": str(exc)}
            )
            return JSONResponse({"error": str(exc)}, status_code=400)
        record_web_audit(
            runs_dir,
            action="key.batch",
            outcome="ok",
            detail={"updated": [r["key"] for r in results]},
        )
        return JSONResponse(
            {
                "updated": results,
                "restart_required": True,
                "notice": "Credentials saved. Restart the trading runner to apply.",
            }
        )

    async def config_get(_request: Request) -> JSONResponse:
        return JSONResponse(read_strategy_toml(project_root))

    async def config_put(request: Request) -> JSONResponse:
        if _trading_active():
            msg = "Trading is active. Stop trading before saving strategy.toml, then restart."
            record_web_audit(
                runs_dir, action="config.update", outcome="refused", detail={"error": msg}
            )
            return JSONResponse({"error": msg}, status_code=409)
        try:
            body = await _read_json_dict(request)
            raw_toml = str(body.get("raw_toml") or "")
            result = write_strategy_toml(project_root, raw_toml)
        except WebConfigError as exc:
            record_web_audit(
                runs_dir, action="config.update", outcome="refused", detail={"error": str(exc)}
            )
            return JSONResponse({"error": str(exc)}, status_code=400)
        record_web_audit(runs_dir, action="config.update", outcome="ok")
        result["restart_required"] = True
        result["notice"] = "Configuration saved. Restart the trading runner to apply."
        return JSONResponse(result)

    async def control_pause(request: Request) -> JSONResponse:
        try:
            body = await _read_json_dict(request)
            active = bool(body.get("active", True))
            reason = str(body.get("reason") or "set from localhost web")
            result = set_pause_switch(project_root, active=active, reason=reason)
        except WebConfigError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        record_web_audit(
            runs_dir,
            action="control.pause",
            outcome="ok",
            detail={"pause_armed": result["pause_armed"]},
        )
        return JSONResponse(result)

    async def control_kill(request: Request) -> JSONResponse:
        try:
            body = await _read_json_dict(request)
            active = bool(body.get("active", True))
            reason = str(body.get("reason") or "armed from localhost web")
            confirm_phrase = str(body.get("confirm_phrase") or "")
            result = set_kill_switch(
                project_root, active=active, reason=reason, confirm_phrase=confirm_phrase
            )
        except (WebConfigError, WebControlError) as exc:
            record_web_audit(
                runs_dir, action="control.kill", outcome="refused", detail={"error": str(exc)}
            )
            return JSONResponse({"error": str(exc)}, status_code=400)
        record_web_audit(
            runs_dir,
            action="control.kill",
            outcome="ok",
            detail={"kill_armed": result["kill_armed"]},
        )
        return JSONResponse(result)

    async def runner_status(_request: Request) -> JSONResponse:
        return JSONResponse(proc_supervisor.status())

    async def runner_preflight(request: Request) -> JSONResponse:
        raw_mode = str(request.query_params.get("mode") or "paper").lower()
        try:
            target_mode = RunnerMode(raw_mode)
        except ValueError:
            return JSONResponse({"error": f"unknown mode {raw_mode!r}"}, status_code=400)
        result = preflight_runner_mode(project_root, target_mode)
        st = proc_supervisor.status()
        if st.get("running") and st.get("mode") != target_mode.value:
            result["conflict"] = (
                f"Runner is active in {str(st.get('mode')).upper()} mode (PID {st.get('pid')}). "
                "Stop trading before switching modes."
            )
            result["ready"] = False
        return JSONResponse(result)

    async def runner_start(request: Request) -> JSONResponse:
        try:
            body = await _read_json_dict(request)
            raw_mode = str(body.get("mode") or "paper").lower()
            target_mode = RunnerMode(raw_mode)
            result = proc_supervisor.start(target_mode)
        except (ValueError, WebConfigError, WebControlError) as exc:
            err_msg = str(exc)
            code = 409 if "already active" in err_msg else 400
            record_web_audit(
                runs_dir, action="runner.start", outcome="refused", detail={"error": err_msg}
            )
            return JSONResponse({"error": err_msg}, status_code=code)
        record_web_audit(
            runs_dir,
            action="runner.start",
            outcome="ok",
            detail={"mode": target_mode.value, "pid": result.get("pid")},
        )
        return JSONResponse(result)

    async def runner_stop(_request: Request) -> JSONResponse:
        try:
            result = proc_supervisor.stop()
        except WebControlError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
        record_web_audit(runs_dir, action="runner.stop", outcome="ok")
        return JSONResponse(result)

    async def audit_list(_request: Request) -> JSONResponse:
        return JSONResponse({"entries": read_web_audit(runs_dir)})

    async def portfolio_get(_request: Request) -> JSONResponse:
        return JSONResponse(read_portfolio_state(project_root, runs_dir))

    async def agents_get(_request: Request) -> JSONResponse:
        return JSONResponse(read_agents_state(runs_dir))

    static_dir = Path(__file__).resolve().parent / "static"
    routes: list[Route | Mount] = [
        Route("/", index, methods=["GET"]),
        Mount("/static", app=StaticFiles(directory=str(static_dir)), name="static"),
        Route("/api/v1/health", health, methods=["GET"]),
        Route("/api/v1/desk/snapshot", snapshot, methods=["GET"]),
        Route("/api/v1/desk/stream", stream, methods=["GET"]),
        Route("/api/v1/keys", keys_status, methods=["GET"]),
        Route("/api/v1/keys/verify", keys_verify, methods=["POST"]),
        Route("/api/v1/keys", keys_update, methods=["PUT"]),
        Route("/api/v1/keys/batch", keys_batch_update, methods=["PUT"]),
        Route("/api/v1/config", config_get, methods=["GET"]),
        Route("/api/v1/config", config_put, methods=["PUT"]),
        Route("/api/v1/controls/pause", control_pause, methods=["POST"]),
        Route("/api/v1/controls/kill", control_kill, methods=["POST"]),
        Route("/api/v1/runner/status", runner_status, methods=["GET"]),
        Route("/api/v1/runner/preflight", runner_preflight, methods=["GET"]),
        Route("/api/v1/runner/start", runner_start, methods=["POST"]),
        Route("/api/v1/runner/stop", runner_stop, methods=["POST"]),
        Route("/api/v1/audit", audit_list, methods=["GET"]),
        Route("/api/v1/portfolio", portfolio_get, methods=["GET"]),
        Route("/api/v1/agents", agents_get, methods=["GET"]),
    ]
    app = Starlette(routes=routes)
    app.add_middleware(LocalhostSecurityMiddleware, token=token)
    return app
