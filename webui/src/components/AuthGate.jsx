import React, { useState } from "react";
import { verifyToken } from "../lib/api.js";

export default function AuthGate({ initialBaseUrl, onAuthenticated }) {
  const [apiBaseUrl, setApiBaseUrl] = useState(initialBaseUrl || "");
  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (!token.trim()) {
      setError("请输入访问 Token");
      return;
    }
    setLoading(true);
    setError("");
    try {
      await verifyToken(apiBaseUrl, token.trim());
      onAuthenticated({ apiBaseUrl: apiBaseUrl.trim(), token: token.trim() });
    } catch (err) {
      setError(err.message || "鉴权失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={handleSubmit}>
        <div className="auth-title">
          <span className="brand-dot" />
          <span>Tensorplex</span>
        </div>

        <label className="field">
          <span>API 地址（留空默认当前站点）</span>
          <input
            type="text"
            value={apiBaseUrl}
            onChange={(e) => setApiBaseUrl(e.target.value)}
            placeholder="https://your-gpu-host:8000"
          />
        </label>

        <label className="field">
          <span>Access Token</span>
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="输入 API_KEY"
            autoComplete="off"
            autoFocus
            required
          />
        </label>

        {error && <div className="auth-error">{error}</div>}

        <button className="btn primary lg full" type="submit" disabled={loading}>
          {loading ? "验证中..." : "进入"}
        </button>
      </form>
    </div>
  );
}
