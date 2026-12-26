import React, { useState } from "react";
import { clearApiTraces } from "../lib/inspector.js";

function pretty(val) {
  if (val === null || val === undefined) return "无";
  if (typeof val === "string") return val;
  return JSON.stringify(val, null, 2);
}

export default function InspectorDrawer({ traces, onClose }) {
  const [selectedId, setSelectedId] = useState(null);
  const [viewMode, setViewMode] = useState("plain"); // "plain" | "wire"

  const active =
    traces.find((t) => t.id === selectedId) || (traces.length > 0 ? traces[0] : null);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="inspector-box" onClick={(e) => e.stopPropagation()}>
        <div className="inspector-head">
          <div className="btn-row">
            <span>接口审查（{traces.length}）</span>
            <div className="segmented">
              <button
                type="button"
                className={viewMode === "plain" ? "active" : ""}
                onClick={() => setViewMode("plain")}
              >
                明文（加解密后）
              </button>
              <button
                type="button"
                className={viewMode === "wire" ? "active" : ""}
                onClick={() => setViewMode("wire")}
              >
                实际传输（密文/原始）
              </button>
            </div>
          </div>
          <div className="btn-row">
            <button type="button" className="btn secondary" onClick={clearApiTraces}>
              清空
            </button>
            <button type="button" className="btn secondary" onClick={onClose}>
              关闭
            </button>
          </div>
        </div>

        {traces.length === 0 ? (
          <div className="empty-box">暂无接口调用记录</div>
        ) : (
          <div className="inspector-body">
            <div className="inspector-list">
              {traces.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={`trace-row ${active?.id === t.id ? "active" : ""}`}
                  onClick={() => setSelectedId(t.id)}
                >
                  <div className="trace-top">
                    <span className={`pill ${t.ok ? "ok" : "err"}`}>
                      {t.method} {t.status || "ERR"}
                    </span>
                    {t.encrypted && <span className="pill ok">E2E</span>}
                    <span className="muted">{t.durationMs}ms</span>
                  </div>
                  <div className="trace-path">{t.path}</div>
                  <div className="muted">{t.ts}</div>
                </button>
              ))}
            </div>

            {active && (
              <div className="inspector-detail">
                <div className="trace-summary">
                  <span>
                    {active.method} {active.path} · HTTP {active.status || "ERR"} ·{" "}
                    {active.durationMs}ms
                  </span>
                  {active.error && <span className="trace-err">{active.error}</span>}
                </div>

                <div className="inspector-panes">
                  <div className="pane">
                    <div className="pane-title">
                      {viewMode === "plain" ? "发送内容（明文）" : "发送内容（实际传输）"}
                    </div>
                    <pre>
                      {pretty(viewMode === "plain" ? active.plainRequest : active.wireRequest)}
                    </pre>
                  </div>
                  <div className="pane">
                    <div className="pane-title">
                      {viewMode === "plain" ? "返回内容（解密后）" : "返回内容（实际传输）"}
                    </div>
                    <pre>
                      {pretty(viewMode === "plain" ? active.plainResponse : active.wireResponse)}
                    </pre>
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
