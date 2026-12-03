import {
  applyChartThemes,
  renderDistributionViews,
  renderPortfolioViews,
  renderWorkstationViews,
  resizeAllCharts,
} from "/static/charts.js";
import { renderFlow } from "/static/flow.js";

let latestSnapshot = {
  at: "--",
  mode: "idle",
  switches: { pause_armed: false, kill_armed: false },
  decisions: [],
  fills: [],
  usage_summary: { calls: 0, total_tokens: 0, total_cost_usd: 0 },
  total_cycles: 0,
  placed: 0,
  refused: 0,
  held: 0,
};

let vaultData = { llm_providers: [], venues: [], credentials: [] };
let runnerRunning = false;
const activeToasts = new Map();

function clearNotice(id) {
  const existing = activeToasts.get(id);
  if (existing) {
    if (existing.timer) clearTimeout(existing.timer);
    existing.el.remove();
    activeToasts.delete(id);
  }
}

function notify(id, kind, text, { ttlMs = 0 } = {}) {
  clearNotice(id);
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  const msgSpan = document.createElement("span");
  msgSpan.textContent = text;
  const closeBtn = document.createElement("button");
  closeBtn.className = "toast-close";
  closeBtn.textContent = "x";
  closeBtn.title = "Dismiss";
  closeBtn.addEventListener("click", () => clearNotice(id));
  el.appendChild(msgSpan);
  el.appendChild(closeBtn);
  stack.appendChild(el);
  const timer = ttlMs > 0 ? setTimeout(() => clearNotice(id), ttlMs) : null;
  activeToasts.set(id, { el, timer });
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function isTradingLocked() {
  return runnerRunning || (latestSnapshot.mode && latestSnapshot.mode !== "idle");
}

function syncMutationLocks() {
  const locked = isTradingLocked();
  const cfgBtn = document.getElementById("btn-cfg-save");
  const vaultBtn = document.getElementById("btn-vault-save-batch");
  if (cfgBtn) cfgBtn.disabled = locked;
  if (vaultBtn) vaultBtn.disabled = locked;
  if (locked) {
    const msg = "LOCKED: Stop trading before saving config or keys, then restart runner.";
    const cfgMsg = document.getElementById("cfg-msg");
    const vMsg = document.getElementById("vault-msg");
    if (cfgMsg && !cfgMsg.textContent.startsWith("Rejected")) {
      cfgMsg.textContent = msg;
      cfgMsg.className = "msg-bar warn";
    }
    if (vMsg && !vMsg.textContent.startsWith("Error")) {
      vMsg.textContent = msg;
      vMsg.className = "msg-bar warn";
    }
    notify("mutation-lock", "warn", msg);
  } else {
    clearNotice("mutation-lock");
  }
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("tra_theme", theme);
  document.getElementById("theme-label").textContent =
    theme === "light" ? "Theme: Light" : "Theme: Dark";
  applyChartThemes();
  renderFlow(document.getElementById("flow-container"), latestSnapshot);
  renderDistributionViews(latestSnapshot);
}

function setViewMode(group, mode) {
  const toggle = document.querySelector(`.view-toggle[data-group="${group}"]`);
  if (toggle) {
    toggle.querySelectorAll(".vt-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === mode);
    });
  }
  for (const m of ["line", "ybar", "xbar", "table"]) {
    const pane = document.getElementById(`${group}-pane-${m}`);
    if (pane) pane.classList.toggle("active", m === mode);
  }
  requestAnimationFrame(() => {
    resizeAllCharts();
    if (group === "ws") {
      renderWorkstationViews(
        latestSnapshot.decisions,
        document.getElementById("chart-readout"),
        document.getElementById("chart-title")
      );
    } else if (group === "dist") {
      renderDistributionViews(latestSnapshot);
    }
  });
}

function setTab(name) {
  document.querySelectorAll(".nav-btn[data-tab]").forEach((el) => {
    el.classList.toggle("active", el.dataset.tab === name);
  });
  document.querySelectorAll(".tab-panel").forEach((el) => {
    el.classList.toggle("active", el.id === `tab-${name}`);
  });
  if (name === "workstation") {
    requestAnimationFrame(() => {
      resizeAllCharts();
      renderWorkstationViews(
        latestSnapshot.decisions,
        document.getElementById("chart-readout"),
        document.getElementById("chart-title")
      );
    });
  } else if (name === "portfolio") {
    loadPortfolio();
  } else if (name === "agents") {
    loadAgents();
  } else if (name === "telemetry") {
    requestAnimationFrame(() => {
      resizeAllCharts();
      renderDistributionViews(latestSnapshot);
    });
  } else if (name === "config") {
    loadConfig();
  } else if (name === "vault") {
    loadKeys(false);
  } else if (name === "audit") {
    loadAudit();
  }
}

function renderSnapshot(s) {
  latestSnapshot = s;
  const switches = s.switches || {};
  const decisions = s.decisions || [];
  const latest = decisions[0];

  document.getElementById("exp-mode").textContent = (s.mode || "idle").toUpperCase();
  document.getElementById("kv-inst").textContent = latest ? latest.instrument : "--";
  document.getElementById("kv-cycles").textContent = String(s.total_cycles || 0);
  document.getElementById("kv-placed").textContent = String(s.placed || 0);
  document.getElementById("kv-held").textContent = String(s.held || 0);
  document.getElementById("kv-refused").textContent = String(s.refused || 0);
  document.getElementById("kv-tokens").textContent = String((s.usage_summary || {}).total_tokens || 0);
  document.getElementById("kv-cost").textContent = `$${Number((s.usage_summary || {}).total_cost_usd || 0).toFixed(4)}`;
  document.getElementById("snap-at").textContent = s.at || "--";
  document.getElementById("flow-latest").textContent = latest ? `${latest.instrument} (${latest.outcome})` : "IDLE";

  const btnPause = document.getElementById("btn-pause");
  btnPause.textContent = switches.pause_armed ? "Pause: ON" : "Pause: OFF";
  btnPause.dataset.armed = switches.pause_armed ? "1" : "0";

  const btnKill = document.getElementById("btn-kill-open");
  btnKill.textContent = switches.kill_armed ? "Kill: ARMED" : "Kill: OFF";
  btnKill.dataset.armed = switches.kill_armed ? "1" : "0";

  const swState = document.getElementById("sw-state");
  if (switches.kill_armed) {
    swState.textContent = "KILL ARMED";
    swState.className = "err";
  } else if (switches.pause_armed) {
    swState.textContent = "PAUSED";
    swState.className = "warn";
  } else {
    swState.textContent = "CLEAR";
    swState.className = "ok";
  }

  document.getElementById("status-right").textContent =
    `PAUSE: ${switches.pause_armed ? "ON" : "OFF"} | KILL: ${switches.kill_armed ? "ARMED" : "DISARMED"} | UTC ${new Date().toISOString().slice(11, 19)}`;

  renderFlow(document.getElementById("flow-container"), s);
  renderWorkstationViews(
    decisions,
    document.getElementById("chart-readout"),
    document.getElementById("chart-title")
  );
  renderDistributionViews(s);
  document.getElementById("dist-total").textContent = `${s.total_cycles || 0} cycles`;
  syncMutationLocks();

  const tbody = document.getElementById("decisions-tbody");
  const miniTbody = document.getElementById("ws-mini-tbody");
  tbody.innerHTML = "";
  if (miniTbody) miniTbody.innerHTML = "";

  for (const d of decisions) {
    const tr = document.createElement("tr");
    const cls = d.outcome === "placed" ? "ok" : d.outcome === "held" ? "warn" : "err";
    for (const [val, c] of [
      [d.at || "", ""],
      [d.instrument || "", ""],
      [d.outcome || "", cls],
      [d.mid || "--", "num"],
      [d.spread_bps || "--", "num"],
      [d.net_bps || "--", "num"],
      [d.detail || "", ""],
    ]) {
      const td = document.createElement("td");
      td.textContent = val;
      if (c) td.className = c;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);

    if (miniTbody) {
      const mtr = document.createElement("tr");
      mtr.innerHTML =
        `<td>${String(d.at || "").slice(11, 19)}</td>` +
        `<td>${d.instrument || ""}</td>` +
        `<td class="${cls}">${d.outcome || ""}</td>` +
        `<td class="num">${d.mid || "--"}</td>` +
        `<td class="num">${d.net_bps || "--"}</td>`;
      miniTbody.appendChild(mtr);
    }
  }

  const fillsTbody = document.getElementById("fills-tbody");
  fillsTbody.innerHTML = "";
  const fills = s.fills || [];
  document.getElementById("fills-count").textContent = `${fills.length} fills`;
  for (const f of fills) {
    const tr = document.createElement("tr");
    for (const [val, c] of [
      [f.at || f.timestamp || "--", ""],
      [f.instrument || "--", ""],
      [f.side || "--", ""],
      [f.qty || f.size || "--", "num"],
      [f.price || "--", "num"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (c) td.className = c;
      tr.appendChild(td);
    }
    fillsTbody.appendChild(tr);
  }

  const refTbody = document.getElementById("refusals-tbody");
  refTbody.innerHTML = "";
  for (const d of decisions.filter((row) => row.outcome !== "placed")) {
    const tr = document.createElement("tr");
    const cls = d.outcome === "held" ? "warn" : "err";
    for (const [val, c] of [
      [d.at || "", ""],
      [d.instrument || "", ""],
      [d.outcome || "", cls],
      [d.detail || "", ""],
    ]) {
      const td = document.createElement("td");
      td.textContent = val;
      if (c) td.className = c;
      tr.appendChild(td);
    }
    refTbody.appendChild(tr);
  }
}

async function loadPortfolio() {
  const data = await apiJson("/api/v1/portfolio");
  const acc = data.account || {};
  const perf = data.performance || {};
  document.getElementById("port-conn").textContent =
    `${String(acc.venue || "--").toUpperCase()} (${acc.environment || "--"})`;
  document.getElementById("port-venue").textContent =
    `${String(acc.venue || "--").toUpperCase()} / ${acc.environment || "--"}`;
  document.getElementById("port-tier").textContent = acc.tier || "--";
  document.getElementById("port-equity").textContent =
    acc.declared_equity !== null && acc.declared_equity !== undefined
      ? `$${Number(acc.declared_equity).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
      : "--";

  const cumEl = document.getElementById("port-cum-bps");
  const cum = Number(perf.cumulative_net_bps || 0);
  cumEl.textContent = `${cum >= 0 ? "+" : ""}${cum.toFixed(2)} bps`;
  cumEl.className = `metric-v ${cum >= 0 ? "ok" : "err"}`;

  document.getElementById("port-winrate").textContent = `${Number(perf.win_rate_pct || 0).toFixed(1)}%`;
  document.getElementById("port-maxdd").textContent = `${Number(perf.max_drawdown_bps || 0).toFixed(2)} bps`;
  document.getElementById("port-trades-cnt").textContent =
    `${perf.placed_trades || 0} placed / ${perf.total_cycles || 0} cycles`;
  document.getElementById("port-fills-cnt").textContent = `${(data.fills || []).length} fills`;

  requestAnimationFrame(() => {
    resizeAllCharts();
    renderPortfolioViews(data.equity_series || []);
  });

  const pMini = document.getElementById("port-mini-tbody");
  if (pMini) {
    pMini.innerHTML = "";
    for (const pt of [...(data.equity_series || [])].reverse()) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        `<td>${pt.index}</td><td>${String(pt.at || "").slice(11, 19)}</td>` +
        `<td>${pt.outcome || "--"}</td><td class="num">${Number(pt.cycle_bps || 0).toFixed(2)}</td>` +
        `<td class="num">${Number(pt.cum_bps || 0).toFixed(2)}</td>`;
      pMini.appendChild(tr);
    }
  }

  const tbody = document.getElementById("port-fills-tbody");
  tbody.innerHTML = "";
  for (const f of data.fills || []) {
    const tr = document.createElement("tr");
    for (const [val, c] of [
      [f.at || f.timestamp || "--", ""],
      [f.instrument || "--", ""],
      [f.side || "--", ""],
      [f.qty || f.size || "--", "num"],
      [f.price || "--", "num"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (c) td.className = c;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

async function loadAgents() {
  const data = await apiJson("/api/v1/agents");
  const latest = data.latest;
  const lifeEl = document.getElementById("agent-lifecycle");
  const detEl = document.getElementById("agent-detail");

  lifeEl.innerHTML = "";
  detEl.innerHTML = "";

  if (!latest) {
    document.getElementById("agent-cycle-id").textContent = "NO CYCLES";
    document.getElementById("agent-inst").textContent = "--";
  } else {
    document.getElementById("agent-cycle-id").textContent = latest.cycle_id;
    document.getElementById("agent-inst").textContent = latest.instrument;
    for (const st of latest.lifecycle || []) {
      const box = document.createElement("div");
      box.className = "life-step";
      const cls = st.status === "done" ? "ok" : st.status === "held" ? "warn" : st.status === "refused" ? "err" : "muted";
      box.innerHTML =
        `<div class="metric-k">${st.step}</div>` +
        `<div class="${cls}" style="font-weight:700;font-size:12px;">${String(st.status).toUpperCase()}</div>` +
        `<div class="muted" style="font-size:10px;margin-top:2px;overflow:hidden;text-overflow:ellipsis;">${st.summary || ""}</div>`;
      lifeEl.appendChild(box);
    }

    const a = latest.analyst || {};
    const rows = [
      ["SETUP", a.setup || "--"],
      ["TARGET", a.target || "--"],
      ["CONFIDENCE", a.confidence ?? "--"],
      ["TOKENS", latest.tokens ?? 0],
      ["STOPPED_BY", latest.stopped_by || "--"],
      ["REFUSALS", (latest.refusals || []).join(" | ") || "none"],
      ["THESIS", a.thesis || "--"],
    ];
    for (const [k, v] of rows) {
      const div = document.createElement("div");
      div.className = "kv-row";
      div.style.alignItems = "flex-start";
      div.style.gap = "8px";
      div.innerHTML = `<span class="kv-label">${k}</span><span style="text-align:right;white-space:normal;">${String(v)}</span>`;
      detEl.appendChild(div);
    }
  }

  const uTbody = document.getElementById("agent-usage-tbody");
  uTbody.innerHTML = "";
  for (const u of data.usage_by_role || []) {
    const tr = document.createElement("tr");
    for (const [val, c] of [
      [u.role, ""],
      [u.calls, "num"],
      [u.tokens, "num"],
      [`$${Number(u.cost_usd || 0).toFixed(4)}`, "num"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (c) td.className = c;
      tr.appendChild(td);
    }
    uTbody.appendChild(tr);
  }

  const cTbody = document.getElementById("agent-cycles-tbody");
  cTbody.innerHTML = "";
  for (const cRow of data.cycles || []) {
    const tr = document.createElement("tr");
    const a = cRow.analyst || {};
    const statusText = (cRow.refusals || [])[0] || cRow.stopped_by || (cRow.held ? "held" : "ok");
    for (const [val, cls] of [
      [cRow.cycle_id, ""],
      [cRow.instrument, ""],
      [a.setup || "--", ""],
      [a.target || "--", ""],
      [cRow.tokens || 0, "num"],
      [String(statusText).slice(0, 72), (cRow.refusals || []).length ? "err" : "ok"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (cls) td.className = cls;
      tr.appendChild(td);
    }
    cTbody.appendChild(tr);
  }
}

async function loadConfig() {
  const data = await apiJson("/api/v1/config");
  document.getElementById("cfg-editor").value = data.raw_toml || "";
  const badge = document.getElementById("cfg-valid-badge");
  badge.textContent = data.valid ? "VALID" : "INVALID";
  badge.className = data.valid ? "ok" : "err";
  const cfgMsg = document.getElementById("cfg-msg");
  cfgMsg.textContent = data.error || "strategy.toml loaded";
  cfgMsg.className = data.error ? "msg-bar err" : "msg-bar muted";

  const sum = document.getElementById("cfg-summary");
  sum.innerHTML = "";
  for (const [k, v] of Object.entries(data.summary || {})) {
    const row = document.createElement("div");
    row.className = "kv-row";
    row.innerHTML = `<span class="kv-label">${k}</span><span>${String(v)}</span>`;
    sum.appendChild(row);
  }
  syncMutationLocks();
}

async function saveConfig() {
  const msg = document.getElementById("cfg-msg");
  try {
    const raw = document.getElementById("cfg-editor").value;
    const res = await apiJson("/api/v1/config", {
      method: "PUT",
      body: JSON.stringify({ raw_toml: raw }),
    });
    msg.textContent = res.notice || "Validated and saved atomically. Restart runner to apply.";
    msg.className = "msg-bar ok";
    notify("restart-required", "ok", res.notice || "Config saved. Restart runner to apply.");
    await checkModePreflight();
    document.getElementById("cfg-valid-badge").textContent = "VALID";
    document.getElementById("cfg-valid-badge").className = "ok";
    const sum = document.getElementById("cfg-summary");
    sum.innerHTML = "";
    for (const [k, v] of Object.entries(res.summary || {})) {
      const row = document.createElement("div");
      row.className = "kv-row";
      row.innerHTML = `<span class="kv-label">${k}</span><span>${String(v)}</span>`;
      sum.appendChild(row);
    }
  } catch (err) {
    msg.textContent = `Rejected: ${err.message}`;
    msg.className = "msg-bar err";
  }
}

function renderVaultTargetOptions() {
  const cat = document.getElementById("vault-category").value;
  const targetSel = document.getElementById("vault-target");
  const prev = targetSel.value;
  targetSel.innerHTML = "";

  const list = cat === "llm" ? vaultData.llm_providers || [] : vaultData.venues || [];
  for (const item of list) {
    if (cat === "llm" && !item.key_env) continue;
    const opt = document.createElement("option");
    opt.value = item.name;
    const configured = cat === "llm" ? item.present : (item.present_keys || []).length > 0;
    const tag = cat === "venue" && item.integrated ? " [TRA]" : "";
    const baseName = item.label || item.name.toUpperCase();
    opt.textContent = `${baseName}${tag}${configured ? " [SET]" : ""}`;
    targetSel.appendChild(opt);
  }
  if (prev && [...targetSel.options].some((o) => o.value === prev)) {
    targetSel.value = prev;
  }
  renderVaultDynamicFields();
}

function renderVaultDynamicFields() {
  const cat = document.getElementById("vault-category").value;
  const target = document.getElementById("vault-target").value;
  const box = document.getElementById("vault-dynamic-fields");
  box.innerHTML = "";

  let keys = [];
  let fps = {};
  if (cat === "llm") {
    const p = (vaultData.llm_providers || []).find((x) => x.name === target);
    if (p && p.key_env) {
      keys = [p.key_env];
      if (p.fingerprint) fps[p.key_env] = p.fingerprint;
    }
  } else {
    const v = (vaultData.venues || []).find((x) => x.name === target);
    if (v) {
      keys = v.env_keys || [];
      fps = v.fingerprints || {};
    }
  }

  for (const k of keys) {
    const wrap = document.createElement("div");
    const fp = fps[k];
    wrap.innerHTML =
      `<div class="field-label"><span>${k}</span><span class="${fp ? "ok" : "muted"}">${fp ? `fp:${fp}` : "NOT SET"}</span></div>` +
      `<input class="input vault-secret-input" data-key="${k}" type="password" placeholder="Enter ${k} (leave blank to keep)" autocomplete="new-password">`;
    box.appendChild(wrap);
  }
}

async function loadKeys(verify = false) {
  vaultData = verify
    ? await apiJson("/api/v1/keys/verify", { method: "POST", body: "{}" })
    : await apiJson("/api/v1/keys");

  renderVaultTargetOptions();

  const tbody = document.getElementById("vault-tbody");
  tbody.innerHTML = "";
  for (const row of vaultData.credentials || []) {
    const tr = document.createElement("tr");
    const fps = (row.fingerprints || []).join(", ") || "--";
    for (const [val, c] of [
      [row.what || "", ""],
      [(row.env || []).join(", "), ""],
      [fps, ""],
      [row.installed ? "OK" : "MISSING", row.installed ? "ok" : "err"],
      [row.verdict || "", row.ready ? "ok" : "warn"],
      [row.ready ? "READY" : "NO", row.ready ? "ok" : "err"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (c) td.className = c;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
  syncMutationLocks();
}

async function saveVaultBatch() {
  const msg = document.getElementById("vault-msg");
  const inputs = [...document.querySelectorAll(".vault-secret-input")];
  const entries = inputs
    .map((el) => ({ key: el.dataset.key, value: el.value }))
    .filter((item) => item.value.length > 0);
  if (entries.length === 0) {
    msg.textContent = "Enter at least one credential value to save.";
    msg.className = "msg-bar warn";
    return;
  }
  try {
    const res = await apiJson("/api/v1/keys/batch", {
      method: "PUT",
      body: JSON.stringify({ keys: entries }),
    });
    for (const el of inputs) el.value = "";
    const savedNames = (res.updated || []).map((x) => `${x.key}(${x.fingerprint})`).join(", ");
    msg.textContent = `${res.notice || "Saved atomically (0600)."} [${savedNames}]`;
    msg.className = "msg-bar ok";
    notify("restart-required", "ok", res.notice || "Keys saved. Restart runner to apply.");
    await loadKeys(false);
    await checkModePreflight();
  } catch (err) {
    msg.textContent = `Error: ${err.message}`;
    msg.className = "msg-bar err";
    notify("vault-err", "err", err.message);
  }
}

async function loadAudit() {
  const data = await apiJson("/api/v1/audit");
  const tbody = document.getElementById("audit-tbody");
  tbody.innerHTML = "";
  for (const e of data.entries || []) {
    const tr = document.createElement("tr");
    for (const [val, c] of [
      [e.ts_utc || "", ""],
      [e.action || "", ""],
      [e.outcome || "", e.outcome === "ok" ? "ok" : "err"],
      [JSON.stringify(e.detail || {}), "muted"],
    ]) {
      const td = document.createElement("td");
      td.textContent = String(val);
      if (c) td.className = c;
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
}

async function checkModePreflight() {
  const modeSel = document.getElementById("runner-mode-select");
  const msgEl = document.getElementById("runner-msg");
  const startBtn = document.getElementById("btn-runner-start");
  if (!modeSel || !msgEl) return;

  try {
    const res = await apiJson(`/api/v1/runner/preflight?mode=${encodeURIComponent(modeSel.value)}`);
    if (res.conflict) {
      msgEl.textContent = res.conflict;
      msgEl.className = "warn";
      if (startBtn) startBtn.disabled = true;
      notify("preflight", "warn", res.conflict);
      return;
    }
    if (!res.ready) {
      const detail = (res.issues || []).join("; ");
      msgEl.textContent = `${modeSel.value.toUpperCase()} incomplete: ${detail}`;
      msgEl.className = "err";
      if (startBtn) startBtn.disabled = false;
      notify("preflight", "warn", `${modeSel.value.toUpperCase()} preflight: ${detail}`);
      return;
    }
    msgEl.textContent = `${modeSel.value.toUpperCase()} preflight OK`;
    msgEl.className = "ok";
    if (startBtn) startBtn.disabled = runnerRunning;
    clearNotice("preflight");
  } catch (err) {
    msgEl.textContent = err.message;
    msgEl.className = "err";
  }
}

async function pollRunner() {
  try {
    const st = await apiJson("/api/v1/runner/status");
    runnerRunning = Boolean(st.running);
    const pidEl = document.getElementById("run-pid");
    pidEl.textContent = st.running ? `${st.mode.toUpperCase()} #${st.pid}` : "STOPPED";
    pidEl.className = st.running ? "ok" : "muted";
    const startBtn = document.getElementById("btn-runner-start");
    if (startBtn) startBtn.disabled = runnerRunning;
    document.getElementById("console-status").textContent = st.running ? "RUNNING" : "IDLE";
    if ((st.logs || []).length > 0) {
      document.getElementById("runner-console").textContent = st.logs.join("\n");
    }
    syncMutationLocks();
  } catch {
    // Ignore transient poll errors during shutdown.
  }
}

function wireEvents() {
  document.getElementById("toggle-sidebar").addEventListener("click", () => {
    document.getElementById("workbench").classList.toggle("sidebar-collapsed");
    requestAnimationFrame(resizeAllCharts);
  });

  document.getElementById("btn-theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  document.querySelectorAll(".nav-btn[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setTab(btn.dataset.tab));
  });

  document.querySelectorAll(".view-toggle").forEach((groupEl) => {
    const group = groupEl.dataset.group;
    groupEl.querySelectorAll(".vt-btn").forEach((btn) => {
      btn.addEventListener("click", () => setViewMode(group, btn.dataset.mode));
    });
  });

  document.getElementById("vault-category").addEventListener("change", renderVaultTargetOptions);
  document.getElementById("vault-target").addEventListener("change", renderVaultDynamicFields);
  document.getElementById("btn-vault-save-batch").addEventListener("click", saveVaultBatch);

  document.getElementById("btn-pause").addEventListener("click", async (ev) => {
    const active = ev.currentTarget.dataset.armed !== "1";
    await apiJson("/api/v1/controls/pause", {
      method: "POST",
      body: JSON.stringify({ active, reason: "toggled from localhost workstation" }),
    });
  });

  document.getElementById("btn-kill-open").addEventListener("click", async (ev) => {
    if (ev.currentTarget.dataset.armed === "1") {
      await apiJson("/api/v1/controls/kill", {
        method: "POST",
        body: JSON.stringify({ active: false }),
      });
      return;
    }
    document.getElementById("kill-confirm-box").classList.add("open");
  });

  document.getElementById("btn-kill-cancel").addEventListener("click", () => {
    document.getElementById("kill-confirm-box").classList.remove("open");
    document.getElementById("kill-phrase").value = "";
  });

  document.getElementById("btn-kill-confirm").addEventListener("click", async () => {
    const phrase = document.getElementById("kill-phrase").value;
    try {
      await apiJson("/api/v1/controls/kill", {
        method: "POST",
        body: JSON.stringify({ active: true, confirm_phrase: phrase }),
      });
      document.getElementById("kill-confirm-box").classList.remove("open");
      document.getElementById("kill-phrase").value = "";
    } catch (err) {
      document.getElementById("runner-msg").textContent = err.message;
    }
  });

  document.getElementById("runner-mode-select").addEventListener("change", checkModePreflight);

  document.getElementById("btn-runner-start").addEventListener("click", async () => {
    const mode = document.getElementById("runner-mode-select").value;
    try {
      await apiJson("/api/v1/runner/start", {
        method: "POST",
        body: JSON.stringify({ mode }),
      });
      clearNotice("restart-required");
      clearNotice("preflight");
      clearNotice("runner-err");
      notify("runner-ok", "ok", `Started ${mode.toUpperCase()} runner.`, { ttlMs: 4500 });
      await pollRunner();
      await checkModePreflight();
    } catch (err) {
      document.getElementById("runner-msg").textContent = err.message;
      document.getElementById("runner-msg").className = "err";
      notify("runner-err", "err", err.message);
    }
  });

  document.getElementById("btn-halt-trading").addEventListener("click", async () => {
    try {
      await apiJson("/api/v1/controls/pause", {
        method: "POST",
        body: JSON.stringify({ active: true, reason: "halted via Stop Trading button" }),
      });
      try {
        await apiJson("/api/v1/runner/stop", { method: "POST", body: "{}" });
        notify("halt", "ok", "Trading stopped and PAUSE armed.", { ttlMs: 4500 });
      } catch {
        notify("halt", "warn", "PAUSE armed (no supervised runner active).", { ttlMs: 4500 });
      }
      await pollRunner();
      await checkModePreflight();
    } catch (err) {
      notify("halt", "err", err.message);
    }
  });

  document.getElementById("btn-cfg-reload").addEventListener("click", loadConfig);
  document.getElementById("btn-cfg-save").addEventListener("click", saveConfig);
  document.getElementById("btn-keys-verify").addEventListener("click", () => loadKeys(true));
  document.getElementById("btn-audit-refresh").addEventListener("click", loadAudit);

  window.addEventListener("resize", () => {
    resizeAllCharts();
    renderDistributionViews(latestSnapshot);
  });
}

function startStream() {
  const es = new EventSource("/api/v1/desk/stream");
  const statusLeft = document.getElementById("status-left");
  es.addEventListener("open", () => {
    statusLeft.textContent = "127.0.0.1 | LOCALHOST ONLY | SSE: CONNECTED";
  });
  es.addEventListener("error", () => {
    statusLeft.textContent = "127.0.0.1 | LOCALHOST ONLY | SSE: RECONNECTING";
  });
  es.addEventListener("snapshot", (ev) => {
    renderSnapshot(JSON.parse(ev.data));
  });
}

const savedTheme = localStorage.getItem("tra_theme") || "dark";
applyTheme(savedTheme);
wireEvents();
apiJson("/api/v1/desk/snapshot").then(renderSnapshot).catch(() => {});
startStream();
pollRunner().then(checkModePreflight);
setInterval(pollRunner, 2000);
