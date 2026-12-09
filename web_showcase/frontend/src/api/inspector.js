async function requestJson(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
}

export const inspectorApi = {
  getRecords: () => requestJson("/api/records"),
  getBoardCode: () => requestJson("/api/board-code"),
  getModelInfo: () => requestJson("/model_report.json"),
  getLanInfo: () => requestJson("/api/lan-info"),
  getStreamStatus: () => requestJson("/api/stream-status"),
  getPorts: () => requestJson("/api/ports"),
  getPreview: () => requestJson("/api/preview"),
  syncBoard: (port = "COM9") =>
    requestJson("/api/sync-board", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ port })
    }),
  archiveRecord: (payload) =>
    requestJson("/api/archive", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }),
  sendRemoteCmd: (cmd) =>
    requestJson("/api/remote-cmd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cmd })
    }),
  startStream: (port = "COM9") =>
    requestJson("/api/stream-start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ port })
    }),
  stopStream: () =>
    requestJson("/api/stream-stop", { method: "POST" }),
  clearAll: () =>
    requestJson("/api/clear-all", { method: "POST" }),
  resetDemo: () =>
    requestJson("/api/reset-demo", { method: "POST" }),
  reviewRecord: (seq_id, human_label) =>
    requestJson("/api/review-record", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seq_id, human_label })
    }),
  exportDataset: (include_unreviewed_real = true) =>
    requestJson("/api/export-dataset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ include_unreviewed_real })
    })
};
