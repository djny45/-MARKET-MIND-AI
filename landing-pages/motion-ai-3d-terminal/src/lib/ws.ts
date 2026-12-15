/**
 * WebSocket client for the unified terminal.
 *
 * Default is Binance's public combined ticker stream (keyless, read-only).
 * Operators may override it with NEXT_PUBLIC_WS_URL at build time; REST
 * polling remains authoritative whenever WS is offline, stale, or absent.
 */
export const DEFAULT_WS_URL =
  "wss://stream.binance.com:9443/stream?streams=btcusdt@ticker/ethusdt@ticker/solusdt@ticker/bnbusdt@ticker";

export type WsFrame = { stream?: string; data?: Record<string, unknown>; [key: string]: unknown };

export type FeedStatus = {
  connected: boolean;
  reconnecting: boolean;
  stale: boolean;
  lastFrameAt: number | null;
  detail: string | null;
};

export class ResearchSocket {
  private socket: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private staleTimer: ReturnType<typeof setInterval> | null = null;
  private attempt = 0;
  private closed = false;
  private lastFrameAt: number | null = null;

  private readonly url: string;
  private readonly onFrame: (frame: WsFrame) => void;
  private readonly onStatus: (status: FeedStatus) => void;
  private readonly staleAfterMs: number;

  constructor(
    url: string,
    onFrame: (frame: WsFrame) => void,
    onStatus: (status: FeedStatus) => void,
    staleAfterMs = 15_000,
  ) {
    this.url = url;
    this.onFrame = onFrame;
    this.onStatus = onStatus;
    this.staleAfterMs = staleAfterMs;
  }

  start() {
    if (!this.url || this.closed) return;
    this.connect();
    this.staleTimer = setInterval(() => this.emitStatus(), 5_000);
  }

  private connect() {
    if (this.closed) return;
    this.emitStatus();
    try {
      const socket = new WebSocket(this.url);
      this.socket = socket;
      socket.onopen = () => {
        this.attempt = 0;
        this.lastFrameAt = Date.now();
        this.emitStatus();
      };
      socket.onmessage = (event) => {
        this.lastFrameAt = Date.now();
        try {
          const frame = JSON.parse(String(event.data)) as WsFrame;
          this.onFrame(frame);
        } catch {
          // Ignore malformed frames without killing the connection.
        }
        this.emitStatus();
      };
      socket.onerror = () => this.emitStatus();
      socket.onclose = () => {
        this.socket = null;
        if (this.closed) return;
        this.attempt += 1;
        const delay = Math.min(15_000, 750 * 2 ** Math.min(this.attempt, 5));
        this.reconnectTimer = setTimeout(() => this.connect(), delay);
        this.emitStatus();
      };
    } catch {
      this.attempt += 1;
      this.reconnectTimer = setTimeout(
        () => this.connect(),
        Math.min(15_000, 750 * 2 ** Math.min(this.attempt, 5)),
      );
    }
  }

  private emitStatus() {
    const connected = this.socket?.readyState === WebSocket.OPEN;
    const stale = connected && this.lastFrameAt !== null && Date.now() - this.lastFrameAt > this.staleAfterMs;
    this.onStatus({
      connected,
      reconnecting: !connected && !this.closed,
      stale,
      lastFrameAt: this.lastFrameAt,
      detail: !this.url
        ? "No WebSocket URL"
        : connected && stale
          ? "No recent frames"
          : connected
            ? "Live public frames"
            : "Reconnecting",
    });
  }

  stop() {
    this.closed = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    if (this.staleTimer) clearInterval(this.staleTimer);
    this.socket?.close();
    this.socket = null;
    this.emitStatus();
  }
}
