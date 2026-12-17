/**
 * NSE bhavcopy (EOD) — keyless daily equities file.
 *
 * NSE publishes a daily ZIP with one CSV of every listed equity:
 *   https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv.zip
 * No key, no session. This is END-OF-DAY data only (no live quotes), and it
 * is the keyless path for Indian OHLCV/history in the terminal.
 */
import AdmZip from "adm-zip";

export type BhavcopyBar = {
  symbol: string;
  series: string;
  date: string; // YYYY-MM-DD
  open: number;
  high: number;
  low: number;
  close: number;
  prevClose: number;
  quantity: number;
  turnover: number;
};

const BV_SRC = "nse bhavcopy (EOD)";

function num(value: string | undefined): number {
  const parsed = Number(String(value ?? "").replaceAll(",", "").trim());
  return Number.isFinite(parsed) ? parsed : 0;
}

/** Parse the bhavcopy CSV text into bars, optionally filtered by symbol.
 * The current file has no header row (fixed column order); older exports may
 * include one, so both are handled.
 */
export function parseBhavcopy(csv: string, symbolFilter?: string): BhavcopyBar[] {
  const lines = csv.split(/\r?\n/).filter((line) => line.trim().length > 0);
  if (lines.length < 2) return [];
  const first = lines[0]!.split(",");
  const looksLikeHeader = (first[7] ?? "").trim().toLowerCase() === "tckrsymb";
  const indexOf = (positions: number[], names: string[]): number => {
    if (looksLikeHeader) {
      const header = lines[0]!.split(",").map((h) => h.trim().toUpperCase());
      const found = names.map((name) => header.indexOf(name.toUpperCase())).find((index) => index !== -1);
      return found ?? -1;
    }
    return positions[0] ?? -1;
  };
  const iSymbol = indexOf([7], ["TckrSymb"]);
  const iSeries = indexOf([8], ["SctySrs"]);
  const iDate = indexOf([0], ["TradDt"]);
  const iOpen = indexOf([14], ["OpnPric"]);
  const iHigh = indexOf([15], ["HghPric"]);
  const iLow = indexOf([16], ["LwPric"]);
  const iClose = indexOf([17], ["ClsPric"]);
  const iPrev = indexOf([19], ["PrvsClsgPric"]);
  const iQty = indexOf([24], ["TtlTradgVol"]);
  const iVal = indexOf([25], ["TtlTrfVal"]);
  if ([iSymbol, iClose, iOpen].some((index) => index === -1)) return [];

  const start = looksLikeHeader ? 1 : 0;
  const filter = symbolFilter?.trim().toUpperCase();
  const bars: BhavcopyBar[] = [];
  for (const line of lines.slice(start)) {
    const cells = line.split(",");
    const symbol = (cells[iSymbol] ?? "").trim().toUpperCase();
    if (filter && symbol !== filter) continue;
    const rawDate = (cells[iDate] ?? "").trim();
    const date = rawDate.includes("-") ? rawDate : rawDate;
    bars.push({
      symbol,
      series: (cells[iSeries] ?? "EQ").trim(),
      date,
      open: num(cells[iOpen]),
      high: num(cells[iHigh]),
      low: num(cells[iLow]),
      close: num(cells[iClose]),
      prevClose: num(cells[iPrev]),
      quantity: num(cells[iQty]),
      turnover: num(cells[iVal]),
    });
  }
  return bars;
}

export type BhavcopyResult = {
  source: typeof BV_SRC;
  date: string | null;
  bars: BhavcopyBar[];
  detail: string | null;
};

export async function fetchBhavcopyBars(options: {
  date: string; // YYYYMMDD
  symbol?: string;
  signal?: AbortSignal;
}): Promise<BhavcopyResult> {
  const { date, symbol } = options;
  const url = `https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_${date.replace(/\D/g, "")}_F_0000.csv.zip`;
  try {
    const response = await fetch(url, {
      signal: options.signal,
      headers: { "user-agent": "Mozilla/5.0 terminal-bhavcopy", accept: "application/zip,text/csv,*/*" },
    });
    if (!response.ok) return { source: BV_SRC, date: null, bars: [], detail: `HTTP ${response.status}` };
    const buffer = Buffer.from(await response.arrayBuffer());
    const zip = new AdmZip(buffer);
    const entry = zip.getEntries().find((item) => entryNameEndsWithCsv(item.entryName));
    if (!entry) return { source: BV_SRC, date: null, bars: [], detail: "no CSV inside bhavcopy zip" };
    const csv = entry.getData().toString("utf8");
    const bars = parseBhavcopy(csv, symbol);
    if (bars.length === 0) {
      return { source: BV_SRC, date: null, bars: [], detail: symbol ? `symbol ${symbol} not found` : "no rows" };
    }
    return { source: BV_SRC, date: bars[0]?.date ?? null, bars, detail: `${bars.length} rows` };
  } catch (error) {
    return { source: BV_SRC, date: null, bars: [], detail: error instanceof Error ? error.message.slice(0, 120) : "fetch failed" };
  }
}

function entryNameEndsWithCsv(name: string): boolean {
  return name.toLowerCase().endsWith(".csv");
}

export function bhavcopyBarToBacktestBar(bar: BhavcopyBar): {
  timestamp: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
} {
  return {
    timestamp: new Date(`${bar.date}T00:00:00Z`).toISOString(),
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.quantity,
  };
}

export { BV_SRC };
