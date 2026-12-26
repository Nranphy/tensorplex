import React, { useCallback, useEffect, useMemo, useState } from "react";
import AuthGate from "./components/AuthGate.jsx";
import GalleryView from "./components/GalleryView.jsx";
import Header from "./components/Header.jsx";
import SettingsDrawer from "./components/SettingsDrawer.jsx";
import StudioView from "./components/StudioView.jsx";
import { fetchHealth } from "./lib/api.js";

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
  const [showSettings, setShowSettings] = useState(false);
  const [health, setHealth] = useState(null);
  const [toast, setToast] = useState("");

  const showToast = useCallback((msg) => setToast(msg), []);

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

  const refreshHealth = useCallback(async (overrideBaseUrl) => {
    const targetUrl = overrideBaseUrl !== undefined ? overrideBaseUrl : session.apiBaseUrl;
    try {
      const h = await fetchHealth(targetUrl);
      setHealth(h);
    } catch (err) {
      setHealth({ error: err.message });
    }
  }, [session.apiBaseUrl]);

  // Automatically sync backend runtime env (engine, encryption flags, kid, VRAM) on load
  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  // Derive effective runtime config automatically from backend /health + Vite env defaults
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
    setShowSettings(false);
  }

  if (!authenticated) {
    return (
      <AuthGate
        initialBaseUrl={session.apiBaseUrl}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  return (
    <>
      <Header
        activeTab={activeTab}
        onTabChange={setActiveTab}
        health={health}
        e2eEnabled={config.encryptionRequired}
        onToggleSettings={() => setShowSettings((v) => !v)}
        onLogout={handleLogout}
      />

      {showSettings && (
        <SettingsDrawer
          config={config}
          health={health}
          onSave={handleSaveSettings}
          onRefreshHealth={() => refreshHealth()}
        />
      )}

      <main className="main-container">
        {activeTab === "studio" ? (
          <StudioView
            config={config}
            health={health}
            onOpenSettings={() => setShowSettings(true)}
            onToast={showToast}
          />
        ) : (
          <GalleryView config={config} onToast={showToast} />
        )}
      </main>

      {toast && <div className="toast">{toast}</div>}
    </>
  );
}
