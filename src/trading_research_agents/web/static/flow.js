/**
 * Sharp-edged SVG orthogonal execution pipeline for TRA cycles (theme-aware).
 */

function themeColors() {
  const s = getComputedStyle(document.documentElement);
  return {
    ok: s.getPropertyValue("--ok").trim() || "#10b981",
    warn: s.getPropertyValue("--warn").trim() || "#f59e0b",
    err: s.getPropertyValue("--err").trim() || "#ef4444",
    idle: s.getPropertyValue("--muted").trim() || "#64748b",
    bg: s.getPropertyValue("--pane").trim() || "#11161f",
    fg: s.getPropertyValue("--fg").trim() || "#e2e8f0",
  };
}

function nodeStates(snapshot) {
  const switches = snapshot.switches || {};
  const decisions = snapshot.decisions || [];
  const latest = decisions[0] || null;

  if (switches.kill_armed) {
    return [
      { id: "MARKET", sub: "FEED", state: "ok" },
      { id: "DECISION", sub: "HALTED", state: "idle" },
      { id: "COST", sub: "GATE", state: "idle" },
      { id: "RISK", sub: "KILL ARMED", state: "err" },
      { id: "EXEC", sub: "FLATTEN", state: "err" },
      { id: "VENUE", sub: "STOPPED", state: "err" },
    ];
  }

  if (!latest) {
    return [
      { id: "MARKET", sub: "READY", state: "idle" },
      { id: "DECISION", sub: "WAITING", state: "idle" },
      { id: "COST", sub: "FLOOR", state: "idle" },
      { id: "RISK", sub: switches.pause_armed ? "PAUSED" : "GATE", state: switches.pause_armed ? "warn" : "idle" },
      { id: "EXEC", sub: "IDLE", state: "idle" },
      { id: "VENUE", sub: "CCXT", state: "idle" },
    ];
  }

  const out = latest.outcome || "";
  const isPlaced = out === "placed" || out === "intent";
  const isHeld = out === "held";
  const netLabel = latest.net_bps ? `${latest.net_bps}bp` : "CHECK";
  const riskLabel = latest.risk_bps ? `${latest.risk_bps}bp` : "LIMITS";

  return [
    { id: "MARKET", sub: latest.instrument || "DATA", state: "ok" },
    { id: "DECISION", sub: latest.setup || (isHeld ? "JEV HOLD" : "PROPOSE"), state: isHeld ? "warn" : "ok" },
    { id: "COST", sub: netLabel, state: isHeld ? "idle" : (isPlaced ? "ok" : "warn") },
    { id: "RISK", sub: switches.pause_armed ? "PAUSED" : riskLabel, state: isPlaced ? "ok" : (isHeld ? "warn" : "err") },
    { id: "EXEC", sub: out.toUpperCase() || "GATE", state: isPlaced ? "ok" : (isHeld ? "warn" : "err") },
    { id: "VENUE", sub: out === "placed" ? "SENT" : "NO ORDER", state: out === "placed" ? "ok" : "idle" },
  ];
}

export function renderFlow(container, snapshot) {
  if (!container) return;
  const c = themeColors();
  const nodes = nodeStates(snapshot);
  const w = 640;
  const h = 110;
  const boxW = 86;
  const boxH = 54;
  const gap = 18;
  const startX = 14;
  const y = 28;

  let svg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="100%" style="max-height:140px;font-family:var(--mono);">`;
  nodes.forEach((n, idx) => {
    const x = startX + idx * (boxW + gap);
    const stroke = c[n.state] || c.idle;
    if (idx < nodes.length - 1) {
      const x1 = x + boxW;
      const x2 = x1 + gap;
      const midY = y + boxH / 2;
      svg += `<line x1="${x1}" y1="${midY}" x2="${x2}" y2="${midY}" stroke="${stroke}" stroke-width="1.5"/>`;
      svg += `<polygon points="${x2},${midY} ${x2 - 5},${midY - 3} ${x2 - 5},${midY + 3}" fill="${stroke}"/>`;
    }
    svg += `<rect x="${x}" y="${y}" width="${boxW}" height="${boxH}" fill="${c.bg}" stroke="${stroke}" stroke-width="1.5"/>`;
    svg += `<rect x="${x}" y="${y}" width="${boxW}" height="4" fill="${stroke}"/>`;
    svg += `<text x="${x + boxW / 2}" y="${y + 24}" text-anchor="middle" fill="${c.fg}" font-size="10" font-weight="700">${n.id}</text>`;
    svg += `<text x="${x + boxW / 2}" y="${y + 41}" text-anchor="middle" fill="${stroke}" font-size="9">${String(n.sub).slice(0, 11)}</text>`;
  });
  svg += "</svg>";
  container.innerHTML = svg;
}
