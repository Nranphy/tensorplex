import React from "react";

export default function Header({
  activeTab,
  onTabChange,
  health,
  e2eEnabled,
  onToggleSettings,
  onLogout,
}) {
  const healthClass = !health
    ? "pill"
    : health.error
      ? "pill err"
      : health.engine_ready
        ? "pill ok"
        : "pill warn";

  const healthLabel = !health
    ? "连接中"
    : health.error
      ? "离线"
      : health.engine_ready
        ? `${health.engine}`
        : `启动中 · ${health.engine}`;

  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-dot" />
        <span>Tensorplex</span>
        <span className={healthClass}>{healthLabel}</span>
      </div>

      <nav className="tabs" role="tablist">
        <button
          type="button"
          className={`tab-btn ${activeTab === "studio" ? "active" : ""}`}
          onClick={() => onTabChange("studio")}
        >
          生成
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
