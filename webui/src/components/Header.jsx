import React from "react";

export default function Header({
  activeTab,
  onTabChange,
  studioBusy,
  health,
  e2eEnabled,
  traceCount,
  onToggleInspector,
  onToggleSettings,
  onRefreshHealth,
  onLogout,
}) {
  const isError = Boolean(health?.error || health?.status === "error");
  const isReady = Boolean(health && !isError && health.engine_ready);
  const isStarting = Boolean(health && !isError && !health.engine_ready);

  const healthClass = !health
    ? "pill"
    : isError
      ? "pill err"
      : isReady
        ? "pill ok"
        : "pill warn";

  const healthLabel = !health
    ? "连接中"
    : health.error
      ? "离线"
      : health.status === "error"
        ? "启动失败"
        : isReady
          ? `就绪 · ${health.engine}`
          : `启动中 · ${health.engine}`;

  return (
    <header className="topbar">
      <div className="brand">
        <span className={`brand-dot ${isReady ? "ok" : isStarting ? "warn" : isError ? "err" : ""}`} />
        <span>Tensorplex</span>
        <button
          type="button"
          className={`${healthClass} pill-btn`}
          onClick={onRefreshHealth}
          title="点击刷新后端状态"
        >
          {healthLabel}
        </button>
      </div>

      <nav className="tabs" role="tablist">
        <button
          type="button"
          className={`tab-btn ${activeTab === "studio" ? "active" : ""}`}
          onClick={() => onTabChange("studio")}
        >
          生成
          {studioBusy && <span className="tab-busy-dot" aria-label="任务进行中" />}
        </button>
        <button
          type="button"
          className={`tab-btn ${activeTab === "gallery" ? "active" : ""}`}
          onClick={() => onTabChange("gallery")}
        >
          成品库
        </button>
      </nav>

      <div className="topbar-right">
        <span className={`pill ${e2eEnabled ? "ok" : ""}`}>
          {e2eEnabled ? "E2E 客户端解密" : "明文"}
        </span>
        <button type="button" className="btn secondary" onClick={onToggleInspector}>
          请求审查{traceCount > 0 ? ` (${traceCount})` : ""}
        </button>
        <button type="button" className="btn secondary" onClick={onToggleSettings}>
          密钥设置
        </button>
        <button type="button" className="btn secondary" onClick={onLogout}>
          退出
        </button>
      </div>
    </header>
  );
}
