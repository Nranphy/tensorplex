import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AuthGate from "./components/AuthGate.jsx";
import GalleryView from "./components/GalleryView.jsx";
import Header from "./components/Header.jsx";
import SettingsDrawer from "./components/SettingsDrawer.jsx";
import StudioView from "./components/StudioView.jsx";
import { fetchHealth, setUnauthorizedHandler, verifyToken } from "./lib/api.js";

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
  const initialSessionRef = useRef(null);
  if (initialSessionRef.current === null) {
    initialSessionRef.current = loadInitialSession();
  }

  const [session, setSession] = useState(initialSessionRef.current);
  const [authenticated, setAuthenticated] = useState(false);
  const [checkingAuth, setCheckingAuth] = useState(Boolean(initialSessionRef.current.token));
  const [activeTab, setActiveTab] = useState("studio");
  const [showSettings, setShowSettings] = useState(false);
  const [health, setHealth] = useState(null);
  const [toast, setToast] = useState("");

  const showToast = useCallback((msg) => setToast(msg), []);

  useEffect(() => {
    if (!toast) return undefined;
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

  const refreshHealth = useCallback(async () => {
    try {
      const h = await fetchHealth(session.apiBaseUrl);
      setHealth(h);
    } catch (err) {
      setHealth({ error: err.message });
    }
  }, [session.apiBaseUrl]);

  // Automatically sync backend runtime env whenever apiBaseUrl changes
  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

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
    if (apiBaseUrl === session.apiBaseUrl) {
      refreshHealth();
    }
  }

  function handleSaveSettings(partial) {
    const next = { ...session, ...partial };
    persistSession(next);
    setShowSettings(false);
    showToast("已保存");
  }

  const handleLogout = useCallback(() => {
    sessionStorage.removeItem(SESSION_KEY);
    setSession((prev) => ({
      apiBaseUrl: prev.apiBaseUrl,
      token: "",
      cryptoKeyB64: "",
      cryptoPrevKeys: "",
    }));
    setAuthenticated(false);
    setShowSettings(false);
  }, []);

  // Re-verify persisted session token once on startup
  useEffect(() => {
    let active = true;
    const initial = initialSessionRef.current;
    if (!initial.token) {
      setCheckingAuth(false);
      return undefined;
    }
    verifyToken(initial.apiBaseUrl, initial.token)
      .then(() => {
        if (active) setAuthenticated(true);
      })
      .catch(() => {
        if (active) handleLogout();
      })
      .finally(() => {
        if (active) setCheckingAuth(false);
      });
    return () => {
      active = false;
    };
  }, [handleLogout]);

  // Automatically clear session and return to AuthGate on any 401/403 API response
  useEffect(() => {
    setUnauthorizedHandler(() => {
      handleLogout();
      setToast("Token 已失效，请重新验证");
    });
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  return (
    <>
      {checkingAuth ? (
        <div className="auth-page">
          <div className="muted">验证会话中...</div>
        </div>
      ) : !authenticated ? (
        <AuthGate
          initialBaseUrl={session.apiBaseUrl}
          onAuthenticated={handleAuthenticated}
        />
      ) : (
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
              onRefreshHealth={refreshHealth}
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
        </>
      )}

      {toast && <div className="toast">{toast}</div>}
    </>
  );
}
