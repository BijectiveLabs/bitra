/**
 * Non-overlapping chart views: Line (LightweightCharts), Y-Bar (LightweightCharts), X-Bar (Canvas).
 */

const chartRegistry = new Map();

function themePalette() {
  const s = getComputedStyle(document.documentElement);
  return {
    bg: s.getPropertyValue("--bg").trim() || "#090c10",
    fg: s.getPropertyValue("--fg").trim() || "#e6edf3",
    muted: s.getPropertyValue("--muted").trim() || "#7d8590",
    grid: s.getPropertyValue("--bdr").trim() || "#1e2634",
    ok: s.getPropertyValue("--ok").trim() || "#2ea043",
    warn: s.getPropertyValue("--warn").trim() || "#d29922",
    err: s.getPropertyValue("--err").trim() || "#f85149",
    accent: s.getPropertyValue("--accent").trim() || "#58a6ff",
  };
}

function getOrCreateSingleSeries(container, kind) {
  if (!container || typeof window.LightweightCharts === "undefined") return null;
  const existing = chartRegistry.get(container);
  if (existing) {
    if (container.clientWidth > 0 && container.clientHeight > 0) {
      existing.chart.applyOptions({
        width: container.clientWidth,
        height: container.clientHeight,
      });
    }
    return existing;
  }

  const pal = themePalette();
  const chart = window.LightweightCharts.createChart(container, {
    width: Math.max(240, container.clientWidth || 400),
    height: Math.max(150, container.clientHeight || 200),
    layout: {
      background: { color: pal.bg },
      textColor: pal.muted,
      fontFamily: "ui-monospace, monospace",
      fontSize: 11,
    },
    grid: {
      vertLines: { color: pal.grid },
      horzLines: { color: pal.grid },
    },
    rightPriceScale: { borderColor: pal.grid },
    timeScale: { borderColor: pal.grid, timeVisible: true },
    crosshair: { mode: 0 },
  });

  const series =
    kind === "ybar"
      ? chart.addHistogramSeries({
          priceFormat: { type: "price", precision: 2, minMove: 0.01 },
        })
      : chart.addAreaSeries({
          lineColor: pal.accent,
          topColor: "rgba(88, 166, 255, 0.24)",
          bottomColor: "rgba(88, 166, 255, 0.02)",
          lineWidth: 2,
        });

  const ro = new ResizeObserver(() => {
    if (container.clientWidth > 0 && container.clientHeight > 0) {
      chart.applyOptions({ width: container.clientWidth, height: container.clientHeight });
    }
  });
  ro.observe(container);

  const bundle = { chart, series, kind };
  chartRegistry.set(container, bundle);
  return bundle;
}

export function applyChartThemes() {
  const pal = themePalette();
  for (const { chart } of chartRegistry.values()) {
    chart.applyOptions({
      layout: { background: { color: pal.bg }, textColor: pal.muted },
      grid: { vertLines: { color: pal.grid }, horzLines: { color: pal.grid } },
      rightPriceScale: { borderColor: pal.grid },
      timeScale: { borderColor: pal.grid },
    });
  }
}

export function resizeAllCharts() {
  for (const [container, { chart }] of chartRegistry.entries()) {
    if (container.clientWidth > 0 && container.clientHeight > 0) {
      chart.applyOptions({ width: container.clientWidth, height: container.clientHeight });
      chart.timeScale().fitContent();
    }
  }
}

function parseCycleTimestamp(atStr, fallbackIdx) {
  const iso = String(atStr || "").replace(
    /^(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})Z.*$/,
    "$1T$2:$3:$4Z"
  );
  const ms = Date.parse(iso);
  if (!Number.isNaN(ms)) {
    return Math.floor(ms / 1000) + fallbackIdx;
  }
  return 1700000000 + fallbackIdx * 60;
}

function drawHorizontalBars(canvas, items) {
  if (!canvas || !canvas.parentElement) return;
  const pal = themePalette();
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;

  const dpr = window.devicePixelRatio || 1;
  const w = Math.floor(rect.width);
  const h = Math.floor(rect.height);
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = pal.bg;
  ctx.fillRect(0, 0, w, h);

  if (items.length === 0) {
    ctx.fillStyle = pal.muted;
    ctx.font = "11px ui-monospace, monospace";
    ctx.fillText("NO DATA", 14, 28);
    return;
  }

  const maxAbs = Math.max(1, ...items.map((i) => Math.abs(i.value)));
  const rowH = Math.max(20, Math.min(34, Math.floor((h - 16) / items.length)));
  const labelW = 108;
  const valW = 74;
  const barMaxW = Math.max(40, w - labelW - valW - 18);

  items.forEach((item, idx) => {
    const y = 8 + idx * rowH;
    if (y + rowH > h) return;
    const barW = Math.max(2, Math.round((Math.abs(item.value) / maxAbs) * barMaxW));

    ctx.fillStyle = pal.muted;
    ctx.font = "11px ui-monospace, monospace";
    ctx.textAlign = "left";
    ctx.fillText(String(item.label).slice(0, 14), 10, y + 14);

    ctx.fillStyle = pal.grid;
    ctx.fillRect(labelW, y + 3, barMaxW, 14);

    ctx.fillStyle = item.color || pal.accent;
    ctx.fillRect(labelW, y + 3, barW, 14);

    ctx.fillStyle = pal.fg;
    ctx.textAlign = "right";
    ctx.fillText(item.display, w - 10, y + 14);
  });
}

export function renderWorkstationViews(decisions, readoutEl, titleEl) {
  const pal = themePalette();
  const ordered = [...(decisions || [])].reverse();
  const hasPlaced = ordered.some((d) => d.outcome === "placed");
  let cum = 0;
  let lastTime = 0;
  let lastMid = 0;
  const lineData = [];
  const ybarData = [];

  ordered.forEach((d, idx) => {
    let t = parseCycleTimestamp(d.at, idx);
    if (t <= lastTime) t = lastTime + 1;
    lastTime = t;

    const netVal = Number.parseFloat(d.net_bps || "0") || 0;
    const midVal = Number.parseFloat(d.mid || "0") || 0;
    const spreadVal = Number.parseFloat(d.spread_bps || "0") || 0;
    if (midVal > 0) lastMid = midVal;

    const color = d.outcome === "placed" ? pal.ok : d.outcome === "held" ? pal.warn : pal.err;
    if (hasPlaced) {
      if (d.outcome === "placed") cum += netVal;
      lineData.push({ time: t, value: Number(cum.toFixed(4)) });
      ybarData.push({ time: t, value: Number(netVal.toFixed(4)), color });
    } else if (midVal > 0) {
      lineData.push({ time: t, value: midVal });
      ybarData.push({ time: t, value: spreadVal > 0 ? spreadVal : 1, color });
    }
  });

  if (titleEl) {
    titleEl.textContent = hasPlaced ? "Cumulative Net bps" : "Observed Mid Price & Outcomes";
  }
  if (readoutEl) {
    readoutEl.textContent = hasPlaced
      ? `CUM: ${cum >= 0 ? "+" : ""}${cum.toFixed(2)} bps`
      : lastMid > 0
        ? `LAST MID: ${lastMid.toLocaleString()} (${ordered.length} cycles)`
        : `${ordered.length} cycles`;
  }

  const lineBundle = getOrCreateSingleSeries(document.getElementById("ws-pane-line"), "line");
  if (lineBundle) {
    lineBundle.series.applyOptions({
      lineColor: hasPlaced ? (cum >= 0 ? pal.ok : pal.err) : pal.accent,
    });
    lineBundle.series.setData(lineData);
    lineBundle.chart.timeScale().fitContent();
  }

  const ybarBundle = getOrCreateSingleSeries(document.getElementById("ws-pane-ybar"), "ybar");
  if (ybarBundle) {
    ybarBundle.series.setData(ybarData);
    ybarBundle.chart.timeScale().fitContent();
  }

  const xbarItems = [...(decisions || [])].slice(0, 8).map((d) => {
    const val = hasPlaced
      ? Number.parseFloat(d.net_bps || "0") || 0
      : Number.parseFloat(d.mid || "0") || 0;
    return {
      label: String(d.at || "").slice(11, 19) || d.instrument || "--",
      value: val,
      display: hasPlaced ? `${val.toFixed(2)}bp` : val > 0 ? val.toLocaleString() : d.outcome,
      color: d.outcome === "placed" ? pal.ok : d.outcome === "held" ? pal.warn : pal.err,
    };
  });
  drawHorizontalBars(document.getElementById("ws-xbar-canvas"), xbarItems);
}

export function renderPortfolioViews(equitySeries) {
  const pal = themePalette();
  let lastTime = 0;
  const lineData = [];
  const ybarData = [];

  (equitySeries || []).forEach((pt, idx) => {
    let t = parseCycleTimestamp(pt.at, idx);
    if (t <= lastTime) t = lastTime + 1;
    lastTime = t;
    lineData.push({ time: t, value: Number(pt.cum_bps || 0) });
    ybarData.push({
      time: t,
      value: Number(pt.cycle_bps || 0),
      color: pt.outcome === "placed" ? pal.ok : pt.outcome === "held" ? pal.warn : pal.err,
    });
  });

  const lineBundle = getOrCreateSingleSeries(document.getElementById("port-pane-line"), "line");
  if (lineBundle) {
    lineBundle.series.setData(lineData);
    lineBundle.chart.timeScale().fitContent();
  }

  const ybarBundle = getOrCreateSingleSeries(document.getElementById("port-pane-ybar"), "ybar");
  if (ybarBundle) {
    ybarBundle.series.setData(ybarData);
    ybarBundle.chart.timeScale().fitContent();
  }

  const xbarItems = [...(equitySeries || [])].slice(-8).reverse().map((pt) => ({
    label: String(pt.at || "").slice(11, 19) || `#${pt.index}`,
    value: Number(pt.cycle_bps || 0),
    display: `${Number(pt.cycle_bps || 0).toFixed(2)}bp`,
    color: pt.outcome === "placed" ? pal.ok : pt.outcome === "held" ? pal.warn : pal.err,
  }));
  drawHorizontalBars(document.getElementById("port-xbar-canvas"), xbarItems);
}

export function renderDistributionViews(snapshot) {
  const pal = themePalette();
  const counts = [
    { label: "PLACED", value: snapshot.placed || 0, display: String(snapshot.placed || 0), color: pal.ok },
    { label: "HELD", value: snapshot.held || 0, display: String(snapshot.held || 0), color: pal.warn },
    { label: "REFUSED", value: snapshot.refused || 0, display: String(snapshot.refused || 0), color: pal.err },
    { label: "TOTAL", value: snapshot.total_cycles || 0, display: String(snapshot.total_cycles || 0), color: pal.accent },
  ];
  drawHorizontalBars(document.getElementById("dist-canvas"), counts);

  const lineBundle = getOrCreateSingleSeries(document.getElementById("dist-pane-line"), "line");
  const ybarBundle = getOrCreateSingleSeries(document.getElementById("dist-pane-ybar"), "ybar");
  const seriesPts = counts.slice(0, 3).map((c, idx) => ({
    time: 1700000000 + idx * 86400,
    value: c.value,
    color: c.color,
  }));
  if (lineBundle) {
    lineBundle.series.setData(seriesPts.map(({ time, value }) => ({ time, value })));
    lineBundle.chart.timeScale().fitContent();
  }
  if (ybarBundle) {
    ybarBundle.series.setData(seriesPts);
    ybarBundle.chart.timeScale().fitContent();
  }

  const tbody = document.getElementById("dist-mini-tbody");
  if (tbody) {
    const total = Math.max(1, snapshot.total_cycles || 0);
    tbody.innerHTML = "";
    for (const row of counts) {
      const tr = document.createElement("tr");
      const share = ((row.value / total) * 100).toFixed(1);
      tr.innerHTML = `<td>${row.label}</td><td class="num">${row.value}</td><td class="num">${share}%</td>`;
      tbody.appendChild(tr);
    }
  }
}
