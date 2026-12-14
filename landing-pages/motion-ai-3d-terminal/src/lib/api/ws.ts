/** Auto-reconnecting WebSocket client with stale-frame detection and cleanup. */
import type { FeedStatus } from "./types";

export type WsFrame = { type?: string; [key: string]: unknown };

export class ResearchSocket {
  private socket: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private staleTimer: ReturnType<typeof setInterval> | null = null;
  private attempt = 0;
  private closed = false;
  private lastFrameAt: number | null = null;

  constructor(
    private readonly url: string,
    private readonly onFrame: (frame: WsFrame) => void,
    private readonly onStatus: (status: FeedStatus) => void,
    private readonly staleAfterMs = 15_000,
  ) {}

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
          // Ignore malformed frames but keep the feed alive.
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
      this.reconnectTimer = setTimeout(() => this.connect(), Math.min(15_000, 750 * 2 ** Math.min(this.attempt, 5)));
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
        ? "NEXT_PUBLIC_WS_URL not configured"
        : connected && stale
          ? "No recent frames"
          : connected
            ? "Live frames"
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
