/**
 * MARKET-MIND-AI liquidity terminal.
 *
 * Renders only backend/provider observations. There are no generated prices,
 * random walks, mock books, synthetic heatmap values, or trading signals.
 */

export const DEFAULT_API = (() => {
  // Production is served through the frontend's same-origin /api proxy.
  // Loopback development keeps the convenient local FastAPI default.
  if (typeof window !== "undefined" && window.location?.protocol?.startsWith("http")) {
    const host = window.location.hostname;
    if (host !== "localhost" && host !== "127.0.0.1" && host !== "::1") {
      return window.location.origin;
    }
  }
  return "http://127.0.0.1:8000";
})();
export const POLL_MS = 5000;

export function normalizeApiBase(value) {
  const raw = String(value || "").trim();
  if (!raw) return DEFAULT_API;
  try {
    const url = new URL(raw);
    if (url.protocol !== "http:" && url.protocol !== "https:") return DEFAULT_API;
    return url.origin;
  } catch {
    return DEFAULT_API;
  }
}

export function formatPrice(value, currency = "") {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  const digits = number >= 1000 ? 2 : number >= 1 ? 4 : 6;
  return `${number.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  })}${currency ? ` ${currency}` : ""}`;
}

export function formatChangePct(value) {
  if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) {
    return "—";
  }
  const number = Number(value);
  return `${number >= 0 ? "+" : ""}${number.toFixed(2)}%`;
}

function changeTone(value) {
  if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) {
    return "text-mmt-muted";
  }
  return Number(value) >= 0 ? "text-mmt-green" : "text-mmt-red";
}

export function formatQuantity(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: 6 });
}

export function formatAge(seconds) {
  if (seconds === null || seconds === undefined || !Number.isFinite(Number(seconds))) return "—";
  const value = Number(seconds);
  if (value < 60) return `${Math.round(value)}s`;
  if (value < 3600) return `${Math.round(value / 60)}m`;
  if (value < 86400) return `${Math.round(value / 3600)}h`;
  return `${Math.round(value / 86400)}d`;
}

export function statusLabel(status) {
  const normalized = String(status || "unavailable").toUpperCase();
  return ["LIVE", "DELAYED", "HISTORICAL", "STALE", "UNAVAILABLE", "SYNTHETIC"].includes(normalized)
    ? normalized
    : "UNAVAILABLE";
}

export function statusClass(status) {
  switch (statusLabel(status)) {
    case "LIVE": return "text-mmt-green";
    case "DELAYED": return "text-mmt-amber";
    case "HISTORICAL": return "text-mmt-cyan";
    case "STALE": return "text-mmt-amber";
    case "SYNTHETIC": return "text-violet-300";
    default: return "text-mmt-muted";
  }
}

export function flattenQuotes(snapshot) {
  if (!snapshot || !Array.isArray(snapshot.markets)) return [];
  return snapshot.markets.flatMap((market) =>
    (Array.isArray(market.quotes) ? market.quotes : []).map((quote) => ({
      ...quote,
      market_group: quote.market_group || market.market_group,
    })),
  );
}

export function marketQuotes(snapshot, group) {
  return flattenQuotes(snapshot).filter((quote) => quote.market_group === group);
}

export function sortMovers(quotes) {
  const magnitude = (value) => (
    value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value))
      ? Math.abs(Number(value))
      : -1
  );
  return [...quotes].sort((left, right) => magnitude(right.change_pct) - magnitude(left.change_pct));
}

export function heatmapCells(depth) {
  const metrics = depth?.metrics;
  if (!metrics || !Array.isArray(metrics.heatmap)) return [];
  return metrics.heatmap.map((cell) => ({
    price_low: cell.price_low,
    price_high: cell.price_high,
    bid_volume: cell.bid_volume,
    ask_volume: cell.ask_volume,
    total_volume: cell.total_volume,
    level_count: cell.level_count,
  }));
}

export function observationRows(research) {
  const rows = research?.observations;
  if (!Array.isArray(rows)) return [];
  return rows.map((row) => ({
    kind: row.kind || "observation",
    topic: row.topic || "observation",
    statement: row.statement || "",
    evidence: row.evidence || {},
  }));
}

export function priceSeriesFromTrades(trades) {
  if (!Array.isArray(trades)) return [];
  return trades
    .filter((trade) => Number.isFinite(Number(trade.price)) && Number(trade.price) > 0)
    .map((trade) => ({ timestamp: trade.timestamp, price: Number(trade.price) }));
}

export function priceSeriesFromBars(bars) {
  if (!Array.isArray(bars)) return [];
  return bars
    .filter((bar) => Number.isFinite(Number(bar.close)) && Number(bar.close) > 0)
    .map((bar) => ({ timestamp: bar.timestamp, price: Number(bar.close) }));
}

const state = {
  api: DEFAULT_API,
  snapshot: null,
  liquidity: null,
  workers: [],
  selectedSymbol: "BTCUSDT",
  selectedGroup: "crypto",
  chartPoints: [],
  chartSource: "",
  chartStatus: "unavailable",
  error: "",
};

const $ = (id) => document.getElementById(id);

function setText(id, text, className) {
  const element = $(id);
  if (!element) return;
  element.textContent = text;
  if (className) element.className = className;
}

function setHtml(id, html) {
  const element = $(id);
  if (element) element.innerHTML = html;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function getJson(path) {
  const response = await fetch(`${state.api}${path}`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload && typeof payload.detail === "string"
      ? payload.detail
      : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return payload;
}

function renderTicker(quotes) {
  const rows = quotes.length ? quotes : [];
  if (!rows.length) {
    setHtml("tickerTrack", '<span class="text-[11px] font-mono text-mmt-muted">MARKET DATA UNAVAILABLE · NO PROVIDER OBSERVATIONS</span>');
    setText("tickerSource", "—");
    return;
  }
  const content = rows.map((quote) => {
    const status = statusLabel(quote.status);
    const tone = statusClass(status);
    return `<span class="flex items-center gap-2 text-[11px] font-mono">
      <span class="text-white font-bold">${escapeHtml(quote.symbol)}</span>
      <span class="text-slate-300">${formatPrice(quote.last, quote.currency)}</span>
      <span class="${tone}">${status}</span>
      <span class="w-px h-4 bg-[#1E2E44]"></span>
    </span>`;
  }).join("");
  setHtml("tickerTrack", content + content);
  setText("tickerSource", rows[0].source || "—");
}

function renderWatchlist(quotes) {
  if (!quotes.length) {
    setHtml("watchlist", '<div class="data-unavailable">DATA UNAVAILABLE</div>');
    return;
  }
  setHtml("watchlist", quotes.slice(0, 12).map((quote) => `
    <button class="w-full flex items-center justify-between bg-[#111B2B] border border-[#1E2E44] rounded px-2.5 py-2 hover:border-mmt-orange text-left"
      data-symbol="${escapeHtml(quote.symbol)}" data-group="${escapeHtml(quote.market_group)}">
      <span class="font-semibold text-white">${escapeHtml(quote.symbol)}</span>
      <span class="flex items-center gap-2">
        <span class="text-white">${formatPrice(quote.last, quote.currency)}</span>
        <span class="${statusClass(quote.status)} text-[10px]">${statusLabel(quote.status)}</span>
      </span>
    </button>
  `).join(""));
}

function renderMovers(quotes) {
  const rows = sortMovers(quotes).slice(0, 8);
  if (!rows.length) {
    setHtml("moversBody", '<tr><td colspan="4" class="px-3 py-4 data-unavailable">DATA UNAVAILABLE</td></tr>');
    setText("moverSource", "—");
    return;
  }
  setHtml("moversBody", rows.map((quote) => `
    <tr class="hover:bg-[#111B2B]">
      <td class="px-3 py-2.5 font-semibold text-white">${escapeHtml(quote.symbol)}</td>
      <td class="px-3 py-2.5 text-right text-white">${formatPrice(quote.last, quote.currency)}</td>
      <td class="px-3 py-2.5 text-right ${changeTone(quote.change_pct)}">
        ${formatChangePct(quote.change_pct)}
      </td>
      <td class="px-3 py-2.5 text-right ${statusClass(quote.status)}">${statusLabel(quote.status)}</td>
    </tr>
  `).join(""));
  setText("moverSource", rows[0].source || "—");
}

function renderDepth(depth) {
  const bids = depth?.bids || [];
  const asks = depth?.asks || [];
  const metrics = depth?.metrics;
  const level = (row, tone) => `
    <div class="flex justify-between bg-${tone}/10 border border-${tone}/20 rounded px-2 py-1">
      <span class="text-${tone}">${formatPrice(row[0])}</span>
      <span class="text-white">${formatQuantity(row[1])}</span>
    </div>`;
  setHtml("bids", bids.length
    ? bids.map((row) => level(row, "mmt-green")).join("")
    : '<div class="data-unavailable">DATA UNAVAILABLE</div>');
  setHtml("asks", asks.length
    ? asks.map((row) => level(row, "mmt-red")).join("")
    : '<div class="data-unavailable">DATA UNAVAILABLE</div>');
  setText("bookSymbol", state.selectedSymbol);
  setText("spreadBadge", metrics
    ? `SPREAD ${formatPrice(metrics.spread)} · ${metrics.spread_bps.toFixed(2)} bps`
    : "SPREAD —");
  setText("depthSource", depth?.source
    ? `SOURCE ${depth.source} · ${statusLabel(depth.status)} · AGE ${formatAge(depth.age_seconds)}`
    : `SOURCE — · ${depth?.reason || "DATA UNAVAILABLE"}`);
}

function renderHeatmap(depth) {
  const cells = heatmapCells(depth);
  if (!cells.length) {
    setHtml("liquidityHeatmap", '<div class="data-unavailable">DATA UNAVAILABLE</div>');
    setText("heatmapSource", "—");
    return;
  }
  const max = Math.max(...cells.map((cell) => cell.total_volume), 1);
  setHtml("liquidityHeatmap", cells.map((cell) => {
    const intensity = Math.max(0.08, cell.total_volume / max);
    const bidShare = cell.total_volume ? cell.bid_volume / cell.total_volume : 0;
    const color = bidShare >= 0.5
      ? `rgba(0,230,118,${intensity})`
      : `rgba(255,59,48,${intensity})`;
    return `<div class="heat-cell rounded" style="background:${color}" title="Bid ${formatQuantity(cell.bid_volume)} · Ask ${formatQuantity(cell.ask_volume)}">
      <div class="text-white">${formatPrice(cell.price_low)}–${formatPrice(cell.price_high)}</div>
      <div class="text-slate-200">${formatQuantity(cell.total_volume)} · ${cell.level_count} lvls</div>
    </div>`;
  }).join(""));
  setText("heatmapSource", `${depth.source || "—"} · ${statusLabel(depth.status)}`);
  setText("heatmapNote", "Aggregated from actual order-book levels only. Cell intensity = visible quantity, not future liquidity.");
}

function renderResearch(research) {
  const rows = observationRows(research);
  if (!rows.length) {
    setHtml("researchObservations", '<div class="data-unavailable">DATA UNAVAILABLE</div>');
    return;
  }
  setHtml("researchObservations", rows.map((row) => `
    <article class="rounded border border-[#1E2E44] bg-[#111B2B] p-2">
      <div class="text-[9px] font-mono tracking-widest ${row.kind === "unavailable" ? "text-mmt-amber" : "text-mmt-cyan"}">
        ${escapeHtml(row.kind.toUpperCase())} · ${escapeHtml(row.topic.replaceAll("_", " ").toUpperCase())}
      </div>
      <p class="mt-1 text-[11px] leading-relaxed text-slate-200">${escapeHtml(row.statement)}</p>
      <pre class="mt-1 overflow-auto text-[9px] text-mmt-muted">${escapeHtml(JSON.stringify(row.evidence, null, 2))}</pre>
    </article>
  `).join(""));
}

function renderTrades(trades) {
  const rows = trades?.recent || [];
  if (!rows.length) {
    setHtml("tradeFeed", '<tr><td colspan="5" class="py-3 data-unavailable">DATA UNAVAILABLE</td></tr>');
    setText("tradeStatus", trades?.reason || "UNAVAILABLE");
    return;
  }
  setHtml("tradeFeed", [...rows].reverse().slice(0, 25).map((trade) => `
    <tr>
      <td class="py-1 text-mmt-muted">${escapeHtml(trade.timestamp)}</td>
      <td class="py-1 text-right text-white">${formatPrice(trade.price)}</td>
      <td class="py-1 text-right text-white">${formatQuantity(trade.quantity)}</td>
      <td class="py-1 text-right ${trade.aggressor_side === "buy" ? "text-mmt-green" : "text-mmt-red"}">${escapeHtml(String(trade.aggressor_side || "—").toUpperCase())}</td>
      <td class="py-1 text-right text-mmt-muted">${escapeHtml(trade.source || "—")}</td>
    </tr>
  `).join(""));
  setText("tradeStatus", `${statusLabel(trades.status)} · ${trades.source || "—"} · ${rows.length} PRINTS`);
}

function renderFx(quotes) {
  const rows = marketQuotes({ markets: [{ market_group: "forex", quotes }] }, "forex");
  if (!rows.length) {
    setHtml("forexGrid", '<div class="data-unavailable">DATA UNAVAILABLE</div>');
    setText("fxSource", "—");
    return;
  }
  setHtml("forexGrid", rows.map((quote) => `
    <div class="rounded-lg border border-[#1E2E44] bg-[#111B2B] p-3">
      <div class="text-[11px] font-mono font-bold text-white">${escapeHtml(quote.symbol)}</div>
      <div class="text-[13px] font-mono font-bold text-white">${formatPrice(quote.last, quote.currency)}</div>
      <div class="text-[10px] font-mono ${statusClass(quote.status)}">${statusLabel(quote.status)} · ${escapeHtml(quote.source || "—")}</div>
    </div>
  `).join(""));
  setText("fxSource", rows[0].source || "—");
}

function renderIndia(quotes) {
  if (!quotes.length) {
    setHtml("indiaMovers", '<tr><td colspan="4" class="py-3 data-unavailable">DATA UNAVAILABLE</td></tr>');
    setText("indiaSource", "—");
    return;
  }
  setHtml("indiaMovers", quotes.slice(0, 8).map((quote) => `
    <tr>
      <td class="py-2.5 font-semibold text-white">${escapeHtml(quote.symbol)}</td>
      <td class="py-2.5 text-right">${formatPrice(quote.last, quote.currency)}</td>
      <td class="py-2.5 text-right ${changeTone(quote.change_pct)}">
        ${formatChangePct(quote.change_pct)}
      </td>
      <td class="py-2.5 text-right ${statusClass(quote.status)}">${statusLabel(quote.status)}</td>
    </tr>
  `).join(""));
  setText("indiaSource", quotes[0].source || "—");
}

function renderAgents(workers) {
  if (!workers.length) {
    setHtml("agentGrid", '<div class="data-unavailable">DATA UNAVAILABLE</div>');
    setText("agentCount", "—");
    return;
  }
  setHtml("agentGrid", workers.slice(0, 12).map((worker) => `
    <article class="agent-card bg-mmt-card border border-[#1E2E44] rounded-lg p-3 transition">
      <div class="text-[11px] font-mono font-bold text-white">${escapeHtml(worker.name || worker.id)}</div>
      <div class="text-[10px] font-mono text-mmt-muted">${escapeHtml(String(worker.department || "research").replaceAll("_", " ").toUpperCase())}</div>
      <div class="mt-2 text-[10px] font-mono text-mmt-cyan">${(worker.skill_refs || []).slice(0, 3).map(escapeHtml).join(" · ") || "general research"}</div>
      <div class="mt-2 text-[9px] font-mono text-mmt-muted">PROFILE TEMPLATE · NOT A LIVE AGENT</div>
    </article>
  `).join(""));
  setText("agentCount", `${workers.length} PROFILES`);
}

function drawChart(points, sourceLabel) {
  const canvas = $("mainChart");
  const empty = $("chartEmpty");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  const height = 280;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, width, height);
  if (!points.length) {
    if (empty) empty.style.display = "flex";
    setText("chartNote", "No price observations available for this asset/window.");
    return;
  }
  if (empty) empty.style.display = "none";
  const prices = points.map((point) => point.price);
  const min = Math.min(...prices);
  const max = Math.max(...prices);
  const range = max - min || 1;
  ctx.strokeStyle = "rgba(30,46,68,0.6)";
  for (let i = 1; i < 4; i++) {
    ctx.beginPath(); ctx.moveTo(0, height * i / 4); ctx.lineTo(width, height * i / 4); ctx.stroke();
  }
  ctx.beginPath();
  points.forEach((point, index) => {
    const x = points.length === 1 ? width / 2 : index / (points.length - 1) * width;
    const y = height - ((point.price - min) / range) * height * 0.82 - height * 0.08;
    if (index === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#FF6B00";
  ctx.lineWidth = 2;
  ctx.stroke();
  setText("chartNote", `${points.length} observations · ${sourceLabel} · historical/feed-window data, not a live quote unless labelled LIVE`);
}

async function loadChart() {
  const group = state.selectedGroup;
  if (group === "crypto") {
    const trades = state.liquidity?.trades?.recent || [];
    const points = priceSeriesFromTrades(trades);
    state.chartPoints = points;
    state.chartSource = state.liquidity?.trades?.source || "";
    state.chartStatus = state.liquidity?.trades?.status || "unavailable";
    drawChart(points, state.chartSource || "trade stream");
    return;
  }

  if (group === "us" || group === "india") {
    try {
      const payload = await getJson(`/api/market-data/yahoo?symbol=${encodeURIComponent(state.selectedSymbol)}&interval=1d&limit=120`);
      const points = priceSeriesFromBars(payload.bars || []);
      state.chartPoints = points;
      state.chartSource = payload.source || "yahoo-finance";
      state.chartStatus = payload.status || "historical";
      drawChart(points, `${state.chartSource} · ${statusLabel(state.chartStatus)}`);
    } catch (error) {
      state.chartPoints = [];
      state.chartSource = "";
      state.chartStatus = "unavailable";
      drawChart([], "");
      setText("chartNote", `Historical chart unavailable: ${error instanceof Error ? error.message : String(error)}`);
    }
    return;
  }

  state.chartPoints = [];
  state.chartSource = "";
  state.chartStatus = "unavailable";
  drawChart([], "");
  setText("chartNote", "No OHLCV chart feed is verified for this asset group; no synthetic series is substituted.");
}

function updateHeader() {
  const liquidity = state.liquidity;
  const status = liquidity?.status || "unavailable";
  setText("dataStatus", statusLabel(status), `text-[11px] font-mono font-bold ${statusClass(status)}`);
  setText("feedStatus", `RESEARCH ONLY · ${statusLabel(status)}`);
  setText("feedDetail", liquidity?.data_note || "No broker connection");
  setText("connectionStatus", state.error ? "API ERROR" : "API CONNECTED", "text-[11px] font-mono font-semibold text-white");
  const dot = $("connectionDot");
  if (dot) dot.className = `w-2 h-2 rounded-full ${state.error ? "bg-mmt-red" : "bg-mmt-green"}`;
}

function renderLiquidity() {
  const liquidity = state.liquidity;
  const quote = liquidity?.quote;
  setText("chartSymbol", state.selectedSymbol);
  setText("chartPrice", quote?.last != null ? formatPrice(quote.last, quote.currency) : "—");
  setText("chartSource", quote?.source ? `SOURCE ${quote.source}` : "SOURCE —");
  setText("chartStatus", statusLabel(quote?.status || liquidity?.status));
  setText("statLast", quote?.last != null ? formatPrice(quote.last) : "—");
  setText("statVwap", liquidity?.trades?.summary?.vwap != null ? formatPrice(liquidity.trades.summary.vwap) : "—");
  setText("statVolume", liquidity?.trades?.summary?.volume != null ? formatQuantity(liquidity.trades.summary.volume) : "—");
  setText("statDelta", liquidity?.trades?.summary?.delta != null ? formatQuantity(liquidity.trades.summary.delta) : "—");
  renderDepth(liquidity?.depth);
  renderHeatmap(liquidity?.depth);
  renderResearch(liquidity?.research);
  renderTrades(liquidity?.trades);
  updateHeader();
}

async function loadQuotes() {
  try {
    const snapshot = await getJson("/api/terminal/four-market");
    state.snapshot = snapshot;
    state.error = "";
    const quotes = flattenQuotes(snapshot);
    renderTicker(quotes);
    renderWatchlist(quotes);
    renderMovers(quotes);
    renderFx(marketQuotes(snapshot, "forex"));
    renderIndia(marketQuotes(snapshot, "india"));
  } catch (error) {
    state.error = error instanceof Error ? error.message : String(error);
    renderTicker([]);
    renderWatchlist([]);
    renderMovers([]);
    renderFx([]);
    renderIndia([]);
  }
}

async function loadWorkers() {
  try {
    const payload = await getJson("/api/workers?limit=12");
    state.workers = Array.isArray(payload.workers) ? payload.workers : [];
    renderAgents(state.workers);
  } catch {
    state.workers = [];
    renderAgents([]);
  }
}

async function loadLiquidity() {
  const option = $("assetSelect")?.selectedOptions?.[0];
  if (option) {
    state.selectedSymbol = option.value;
    state.selectedGroup = option.dataset.group || state.selectedGroup;
  }
  try {
    const params = new URLSearchParams({
      symbol: state.selectedSymbol,
      market_group: state.selectedGroup,
      depth_levels: "20",
      heatmap_bins: "12",
      price_tick: state.selectedGroup === "crypto" ? "0.5" : "1",
    });
    state.liquidity = await getJson(`/api/research/liquidity/snapshot?${params.toString()}`);
    state.error = "";
  } catch (error) {
    state.liquidity = null;
    state.error = error instanceof Error ? error.message : String(error);
  }
  renderLiquidity();
  await loadChart();
}

async function refreshAll() {
  await Promise.all([loadQuotes(), loadLiquidity(), loadWorkers()]);
}

function syncAssetOptions() {
  const sidebar = $("assetSelect");
  const top = $("assetSelectTop");
  if (sidebar && top && !top.options.length) top.innerHTML = sidebar.innerHTML;
}

function selectAsset(source, target) {
  const option = source?.selectedOptions?.[0];
  if (!option) return;
  state.selectedSymbol = option.value;
  state.selectedGroup = option.dataset.group || state.selectedGroup;
  if (target) target.value = option.value;
  void loadLiquidity();
}

function bind() {
  $("connectApi")?.addEventListener("click", () => {
    const input = $("apiBase");
    state.api = normalizeApiBase(input?.value);
    try { localStorage.setItem("mm_api_base", state.api); } catch {}
    void refreshAll();
  });
  $("refreshNow")?.addEventListener("click", () => void refreshAll());
  const sidebar = $("assetSelect");
  const top = $("assetSelectTop");
  sidebar?.addEventListener("change", () => selectAsset(sidebar, top));
  top?.addEventListener("change", () => selectAsset(top, sidebar));
  $("watchlist")?.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-symbol]");
    if (!button) return;
    const symbol = button.dataset.symbol;
    if (sidebar) sidebar.value = symbol;
    if (top) top.value = symbol;
    const option = sidebar?.selectedOptions?.[0];
    if (option) {
      state.selectedSymbol = option.value;
      state.selectedGroup = option.dataset.group || state.selectedGroup;
    }
    void loadLiquidity();
  });
}

function startClock() {
  const tick = () => setText("utcClock", new Date().toISOString().slice(11, 19));
  tick();
  setInterval(tick, 1000);
}

async function init() {
  try {
    const saved = localStorage.getItem("mm_api_base");
    if (saved) {
      state.api = normalizeApiBase(saved);
      const input = $("apiBase");
      if (input) input.value = state.api;
    }
  } catch {}
  const input = $("apiBase");
  if (input) input.value = state.api;
  syncAssetOptions();
  bind();
  startClock();
  await refreshAll();
  setInterval(() => { void loadLiquidity(); }, POLL_MS);
  setInterval(() => { void loadQuotes(); }, 60000);
}

if (typeof document !== "undefined") {
  void init();
}
