import React, { useCallback, useEffect, useMemo, useState } from "react";
import AuthGate from "./components/AuthGate.jsx";
import GalleryView from "./components/GalleryView.jsx";
import Header from "./components/Header.jsx";
import InspectorDrawer from "./components/InspectorDrawer.jsx";
import SettingsDrawer from "./components/SettingsDrawer.jsx";
import StudioView from "./components/StudioView.jsx";
import { fetchHealth } from "./lib/api.js";
import { subscribeApiTraces } from "./lib/inspector.js";

const SESSION_KEY = "tensorplex_webui_session_v1";

const ENV_DEFAULTS = {
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL || "").trim(),
  e2eEnabled: String(import.meta.env.VITE_E2E_ENABLED || "").toLowerCase() === "true",
  cryptoKid: (import.meta.env.VITE_CRYPTO_KID || "v1").trim() || "v1",
};

function loadInitialSession() {
  try {
    const raw = JSON.parse(sessionStorage.getItem(SESSION_KEY) || "{}");
    return {
      apiBaseUrl: raw.apiBaseUrl ?? ENV_DEFAULTS.apiBaseUrl,
      token: raw.token || "",
      cryptoKeyB64: raw.cryptoKeyB64 || "",
      cryptoPrevKeys: raw.cryptoPrevKeys || "",
    };
  } catch {
    return {
      apiBaseUrl: ENV_DEFAULTS.apiBaseUrl,
      token: "",
      cryptoKeyB64: "",
      cryptoPrevKeys: "",
    };
  }
}

export default function App() {
  const [session, setSession] = useState(loadInitialSession);
  const [authenticated, setAuthenticated] = useState(() => Boolean(loadInitialSession().token));
  const [activeTab, setActiveTab] = useState("studio");
  const [studioBusy, setStudioBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [showInspector, setShowInspector] = useState(false);
  const [traces, setTraces] = useState([]);
  const [health, setHealth] = useState(null);
  const [toast, setToast] = useState("");

  const showToast = useCallback((msg) => setToast(msg), []);

  useEffect(() => subscribeApiTraces(setTraces), []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 3000);
    return () => clearTimeout(t);
  }, [toast]);

  const persistSession = useCallback((next) => {
    setSession(next);
    try {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
  }, []);

  const refreshHealth = useCallback(
    async (overrideBaseUrl) => {
      const targetUrl = overrideBaseUrl !== undefined ? overrideBaseUrl : session.apiBaseUrl;
      try {
        const h = await fetchHealth(targetUrl);
        setHealth(h);
      } catch (err) {
        setHealth({ error: err.message });
      }
    },
    [session.apiBaseUrl]
  );

  // Initial fetch + automatic live status polling (5s while starting/offline, 30s when ready)
  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  const isReady = Boolean(health && !health.error && health.engine_ready);
  useEffect(() => {
    if (!authenticated) return;
    const intervalMs = isReady ? 30000 : 5000;
    const timer = setInterval(() => refreshHealth(), intervalMs);
    return () => clearInterval(timer);
  }, [authenticated, isReady, refreshHealth]);

  const config = useMemo(() => {
    const hasLiveHealth = Boolean(health && !health.error);
    const payloadEncryption = hasLiveHealth
      ? Boolean(health.payload_encryption_enabled)
      : ENV_DEFAULTS.e2eEnabled;
    const outputEncryption = hasLiveHealth
      ? Boolean(health.output_encryption_enabled)
      : ENV_DEFAULTS.e2eEnabled;
    const cryptoKid =
      (hasLiveHealth && health.payload_encryption_kid) || ENV_DEFAULTS.cryptoKid;

    return {
      ...session,
      e2eEnabled: payloadEncryption,
      outputEncryptionEnabled: outputEncryption,
      encryptionRequired: payloadEncryption || outputEncryption,
      cryptoKid,
    };
  }, [session, health]);

  function handleAuthenticated({ apiBaseUrl, token }) {
    const next = { ...session, apiBaseUrl, token };
    persistSession(next);
    setAuthenticated(true);
    refreshHealth(apiBaseUrl);
  }

  function handleSaveSettings(partial) {
    const next = { ...session, ...partial };
    persistSession(next);
    setShowSettings(false);
    showToast("已保存");
    if (partial.apiBaseUrl !== undefined && partial.apiBaseUrl !== session.apiBaseUrl) {
      refreshHealth(partial.apiBaseUrl);
    }
  }

  function handleLogout() {
    sessionStorage.removeItem(SESSION_KEY);
    setSession({
      apiBaseUrl: session.apiBaseUrl,
      token: "",
      cryptoKeyB64: "",
      cryptoPrevKeys: "",
    });
    setAuthenticated(false);
    setStudioBusy(false);
    setShowSettings(false);
    setShowInspector(false);
  }

  if (!authenticated) {
    return (
      <AuthGate
        initialBaseUrl={session.apiBaseUrl}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  const hasHealthError = Boolean(health?.error || health?.status === "error");
  const isStarting = Boolean(health && !hasHealthError && !health.engine_ready);

  return (
    <>
      <Header
        activeTab={activeTab}
        onTabChange={setActiveTab}
        studioBusy={studioBusy}
        health={health}
        e2eEnabled={config.encryptionRequired}
        traceCount={traces.length}
        onToggleInspector={() => setShowInspector((v) => !v)}
        onToggleSettings={() => setShowSettings((v) => !v)}
        onRefreshHealth={() => refreshHealth()}
        onLogout={handleLogout}
      />

      {/* Live backend status strip */}
      <div className={`status-strip ${hasHealthError ? "err" : isStarting ? "warn" : isReady ? "ok" : ""}`}>
        {!health ? (
          <span>正在获取后端状态...</span>
        ) : health.error ? (
          <span>后端离线：{health.error}</span>
        ) : health.status === "error" ? (
          <span>引擎启动失败：{health.startup_error || "未知错误"}</span>
        ) : !health.engine_ready ? (
          <span>
            引擎启动/模型加载中（{health.model_id} · GPU {health.gpu_count} · 显存{" "}
            {health.vram_free_gb}/{health.vram_total_gb} GB）— 每 5 秒自动刷新
          </span>
        ) : (
          <span>
            后端就绪 · {health.engine} · {health.model_id} · GPU {health.gpu_count} · 显存{" "}
            {health.vram_free_gb}/{health.vram_total_gb} GB
          </span>
        )}
      </div>

      {showSettings && (
        <SettingsDrawer
          config={config}
          health={health}
          onSave={handleSaveSettings}
          onRefreshHealth={() => refreshHealth()}
          onClose={() => setShowSettings(false)}
        />
      )}

      <main className="main-container">
        <div className={activeTab === "studio" ? "" : "tab-panel-hidden"}>
          <StudioView
            config={config}
            health={health}
            onBusyChange={setStudioBusy}
            onOpenSettings={() => setShowSettings(true)}
            onToast={showToast}
          />
        </div>
        {activeTab === "gallery" && (
          <GalleryView config={config} onToast={showToast} />
        )}
      </main>

      {showInspector && (
        <InspectorDrawer traces={traces} onClose={() => setShowInspector(false)} />
      )}

      {toast && <div className="toast">{toast}</div>}
    </>
  );
}
