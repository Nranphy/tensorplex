import React, { useState } from "react";

export default function SettingsDrawer({ config, health, onSave, onRefreshHealth, onClose }) {
  const [apiBaseUrl, setApiBaseUrl] = useState(config.apiBaseUrl);
  const [cryptoKeyB64, setCryptoKeyB64] = useState(config.cryptoKeyB64 || "");
  const [cryptoPrevKeys, setCryptoPrevKeys] = useState(config.cryptoPrevKeys || "");

  const hasHealth = Boolean(health && !health.error);

  function handleSave(e) {
    e?.preventDefault();
    onSave({
      apiBaseUrl: apiBaseUrl.trim(),
      cryptoKeyB64: cryptoKeyB64.trim(),
      cryptoPrevKeys: cryptoPrevKeys.trim(),
    });
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form
        className="settings-modal-box"
        onClick={(e) => e.stopPropagation()}
        onSubmit={handleSave}
      >
        <div className="inspector-head">
          <span>密钥与连接设置</span>
          <button type="button" className="btn secondary" onClick={onClose}>
            关闭
          </button>
        </div>

        <div className="settings-modal-body">
          <label className="field">
            <span>API 地址</span>
            <input
              type="text"
              value={apiBaseUrl}
              onChange={(e) => setApiBaseUrl(e.target.value)}
              placeholder="留空默认当前站点"
            />
          </label>

          <div className="field">
            <span>后端加密状态（自动读取）</span>
            <div className="btn-row" style={{ marginTop: 4 }}>
              <span className={`pill ${config.e2eEnabled ? "ok" : ""}`}>
                载荷加密: {config.e2eEnabled ? "开" : "关"}
              </span>
              <span className={`pill ${config.outputEncryptionEnabled ? "ok" : ""}`}>
                落盘加密: {config.outputEncryptionEnabled ? "开" : "关"}
              </span>
              {config.encryptionRequired && (
                <span className="pill">kid: {config.cryptoKid}</span>
              )}
            </div>
          </div>

          {config.encryptionRequired && (
            <>
              <label className="field">
                <span>本地密钥（32 字节 Base64，仅存当前会话）</span>
                <input
                  type="password"
                  value={cryptoKeyB64}
                  onChange={(e) => setCryptoKeyB64(e.target.value)}
                  placeholder="PAYLOAD_ENCRYPTION_KEY_B64"
                  autoComplete="off"
                />
              </label>
              <label className="field">
                <span>历史密钥 JSON（可选，用于轮换解密旧产物）</span>
                <input
                  type="password"
                  value={cryptoPrevKeys}
                  onChange={(e) => setCryptoPrevKeys(e.target.value)}
                  placeholder='{"v0":"<OLD_KEY_B64>"}'
                  autoComplete="off"
                />
              </label>
            </>
          )}
        </div>

        <div className="settings-modal-foot">
          <span className="muted">
            {hasHealth
              ? `${health.engine} · ${health.model_id} · GPU ${health.gpu_count} · 显存 ${health.vram_free_gb}/${health.vram_total_gb} GB`
              : "未获取到后端状态"}
          </span>
          <div className="btn-row">
            <button type="button" className="btn secondary" onClick={onRefreshHealth}>
              刷新状态
            </button>
            <button type="submit" className="btn primary">
              保存
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
