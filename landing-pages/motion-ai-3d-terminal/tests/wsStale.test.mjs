/** WebSocket stale-data indicator and unmount cleanup. */
import test from "node:test";
import assert from "node:assert/strict";

const { ResearchSocket } = await import("../src/lib/ws.ts");

class FakeSocket {
  static OPEN = 1;
  readyState = 1;
  onopen = null;
  onmessage = null;
  onerror = null;
  onclose = null;
  closed = false;
  close() {
    this.closed = true;
    this.readyState = 3;
    this.onclose?.();
  }
}

test("stale frame indicator flips when no recent message is seen", () => {
  const original = globalThis.WebSocket;
  globalThis.WebSocket = FakeSocket;
  const statuses = [];
  const socket = new ResearchSocket(
    "wss://example.test/feed",
    () => undefined,
    (status) => statuses.push(status),
    1_000,
  );
  try {
    socket.start();
    socket["lastFrameAt"] = Date.now() - 5_000;
    socket["emitStatus"]();
    const stale = statuses.at(-1);
    assert.equal(stale.connected, true);
    assert.equal(stale.stale, true);
    assert.match(stale.detail, /No recent frames/);
  } finally {
    socket.stop();
    globalThis.WebSocket = original;
  }
});

test("stop() marks the feed closed and prevents reconnect", () => {
  const original = globalThis.WebSocket;
  globalThis.WebSocket = FakeSocket;
  const statuses = [];
  const socket = new ResearchSocket("wss://example.test/feed", () => undefined, (status) => statuses.push(status));
  try {
    socket.start();
    const live = socket["socket"];
    socket.stop();
    assert.equal(live?.closed, true);
    assert.equal(socket["closed"], true);
    assert.equal(statuses.at(-1).connected, false);
    assert.equal(statuses.at(-1).reconnecting, false);
  } finally {
    globalThis.WebSocket = original;
  }
});
