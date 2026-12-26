import { decryptJson, decryptTpx1Buffer, isEncryptedEnvelope } from "./crypto.js";

let unauthorizedHandler = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = typeof fn === "function" ? fn : null;
}

function handleUnauthorizedIfNeeded(status) {
  if (status === 401 || status === 403) {
    unauthorizedHandler?.();
  }
}

export function resolveBaseUrl(apiBaseUrl) {
  const cleaned = (apiBaseUrl || "").trim().replace(/\/+$/, "");
  if (cleaned) return cleaned;
  return window.location.protocol.startsWith("http")
    ? window.location.origin
    : "http://127.0.0.1:8000";
}

function buildHeaders(token, extra = {}) {
  const headers = { ...extra };
  if (token && token.trim()) {
    headers.Authorization = `Bearer ${token.trim()}`;
  }
  return headers;
}

export async function verifyToken(apiBaseUrl, token) {
  const url = `${resolveBaseUrl(apiBaseUrl)}/v1/models`;
  const resp = await fetch(url, { headers: buildHeaders(token) });
  if (resp.status === 401 || resp.status === 403) {
    throw new Error("Token 无效或已失效");
  }
  if (!resp.ok) {
    throw new Error(`连接失败 (HTTP ${resp.status})`);
  }
  return resp.json();
}

export async function fetchHealth(apiBaseUrl) {
  const url = `${resolveBaseUrl(apiBaseUrl)}/health`;
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.json();
}

export async function apiJson(config, path, options = {}) {
  const url = `${resolveBaseUrl(config.apiBaseUrl)}${path}`;
  const resp = await fetch(url, {
    ...options,
    headers: buildHeaders(config.token, {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    }),
  });
  const text = await resp.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    throw new Error(`HTTP ${resp.status}`);
  }
  if (!resp.ok) {
    handleUnauthorizedIfNeeded(resp.status);
    throw new Error(data?.error?.message || data?.detail || `HTTP ${resp.status}`);
  }
  if (isEncryptedEnvelope(data)) {
    if (!config.cryptoKeyB64) {
      throw new Error("收到加密响应，请填写本地 AES-256-GCM 密钥。");
    }
    return decryptJson(data, config.cryptoKid, config.cryptoKeyB64, config.cryptoPrevKeys);
  }
  return data;
}

/**
 * Fetch artifact binary; encrypted files ALWAYS request `?decrypt=false`
 * so the platform gateway only sees TPX1 ciphertext, and decrypt in-browser.
 */
export async function fetchArtifactBlob(config, artifact) {
  const isEncrypted = Boolean(artifact.encrypted);
  const query = isEncrypted ? "?decrypt=false" : "";
  const url = `${resolveBaseUrl(config.apiBaseUrl)}/v1/files/${encodeURIComponent(
    artifact.artifact_id
  )}${query}`;

  const resp = await fetch(url, { headers: buildHeaders(config.token) });
  if (!resp.ok) {
    handleUnauthorizedIfNeeded(resp.status);
    throw new Error(`拉取文件失败 (HTTP ${resp.status})`);
  }

  const buf = await resp.arrayBuffer();
  const encryptedFlag =
    isEncrypted || resp.headers.get("X-Artifact-Encrypted") === "true";

  if (encryptedFlag) {
    if (!config.cryptoKeyB64) {
      throw new Error("该产物已加密，请在设置中填写本地解密密钥。");
    }
    const { bytes, contentType } = await decryptTpx1Buffer(
      buf,
      config.cryptoKid,
      config.cryptoKeyB64,
      config.cryptoPrevKeys
    );
    const mime = contentType || artifact.content_type || "application/octet-stream";
    return { blob: new Blob([bytes], { type: mime }), contentType: mime, decryptedLocally: true };
  }

  const mime = artifact.content_type || resp.headers.get("Content-Type") || "application/octet-stream";
  return { blob: new Blob([buf], { type: mime }), contentType: mime, decryptedLocally: false };
}

export function mediaCategory(contentType) {
  const ct = (contentType || "").toLowerCase();
  if (ct.startsWith("video/")) return "video";
  if (ct.startsWith("image/")) return "image";
  if (ct.startsWith("audio/")) return "audio";
  return "other";
}

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = bytes;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function triggerDownload(blobUrl, filename) {
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = filename || "output.bin";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
