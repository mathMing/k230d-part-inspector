export function createInspectorSocket({ onSnapshot, onStatusChange }) {
  let ws = null;
  let paused = false;
  let destroyed = false;
  let reconnectTimer = null;
  let heartbeatTimer = null;
  let attempt = 0;

  function buildUrl() {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}/ws`;
  }

  function clearTimers() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;
    }
  }

  function connect() {
    if (destroyed || paused) return;
    clearTimers();
    onStatusChange?.("connecting");

    try {
      ws = new WebSocket(buildUrl());
    } catch {
      scheduleReconnect();
      return;
    }

    ws.onopen = () => {
      attempt = 0;
      onStatusChange?.("connected");
      heartbeatTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "ping" }));
        }
      }, 25000);
    };

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg && msg.type === "snapshot") {
          onSnapshot?.(msg);
        }
      } catch {
        // 忽略非 JSON 消息
      }
    };

    ws.onerror = () => {
      // onclose 会处理重连
    };

    ws.onclose = () => {
      clearTimers();
      ws = null;
      if (!destroyed && !paused) {
        onStatusChange?.("connecting");
        scheduleReconnect();
      }
    };
  }

  function scheduleReconnect() {
    if (destroyed || paused || reconnectTimer) return;
    const delay = Math.min(8000, 1000 * Math.pow(1.5, attempt));
    attempt = Math.min(attempt + 1, 6);
    reconnectTimer = setTimeout(connect, delay);
  }

  function pause() {
    paused = true;
    clearTimers();
    if (ws) {
      ws.close();
      ws = null;
    }
    onStatusChange?.("paused");
  }

  function resume() {
    paused = false;
    attempt = 0;
    connect();
  }

  function requestSync() {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "sync" }));
    }
  }

  function close() {
    destroyed = true;
    clearTimers();
    if (ws) {
      ws.close();
      ws = null;
    }
  }

  connect();
  return { pause, resume, requestSync, close };
}
