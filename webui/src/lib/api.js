import { decryptJson, decryptTpx1Buffer, isEncryptedEnvelope } from "./crypto.js";
import { recordApiTrace } from "./inspector.js";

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
  const { plainRequest = null, trace = true, ...fetchOpts } = options;
  const method = (fetchOpts.method || "GET").toUpperCase();
  const url = `${resolveBaseUrl(config.apiBaseUrl)}${path}`;
  const t0 = performance.now();

  let wireRequest = null;
  if (typeof fetchOpts.body === "string" && fetchOpts.body) {
    try {
      wireRequest = JSON.parse(fetchOpts.body);
    } catch {
      wireRequest = fetchOpts.body;
    }
  }

  let status = 0;
  let wireResponse = null;
  let plainResponse = null;
  let encrypted = isEncryptedEnvelope(wireRequest);

  try {
    const resp = await fetch(url, {
      ...fetchOpts,
      headers: buildHeaders(config.token, {
        "Content-Type": "application/json",
        ...(fetchOpts.headers || {}),
      }),
    });
    status = resp.status;
    const text = await resp.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      wireResponse = text;
      throw new Error(`HTTP ${resp.status}`);
    }
    wireResponse = data;

    if (!resp.ok) {
      plainResponse = data;
      throw new Error(data?.error?.message || data?.detail || `HTTP ${resp.status}`);
    }

    if (isEncryptedEnvelope(data)) {
      encrypted = true;
      if (!config.cryptoKeyB64) {
        throw new Error("收到加密响应，请填写本地 AES-256-GCM 密钥。");
      }
      plainResponse = await decryptJson(
        data,
        config.cryptoKid,
        config.cryptoKeyB64,
        config.cryptoPrevKeys
      );
      if (trace) {
        recordApiTrace({
          method,
          path,
          status,
          durationMs: Math.round(performance.now() - t0),
          encrypted,
          ok: true,
          plainRequest: plainRequest ?? wireRequest,
          wireRequest,
          wireResponse,
          plainResponse,
        });
      }
      return plainResponse;
    }

    plainResponse = data;
    if (trace) {
      recordApiTrace({
        method,
        path,
        status,
        durationMs: Math.round(performance.now() - t0),
        encrypted,
        ok: true,
        plainRequest: plainRequest ?? wireRequest,
        wireRequest,
        wireResponse,
        plainResponse,
      });
    }
    return data;
  } catch (err) {
    if (trace) {
      recordApiTrace({
        method,
        path,
        status,
        durationMs: Math.round(performance.now() - t0),
        encrypted,
        ok: false,
        error: err.message,
        plainRequest: plainRequest ?? wireRequest,
        wireRequest,
        wireResponse,
        plainResponse: plainResponse ?? { error: err.message },
      });
    }
    throw err;
  }
}

/**
 * Fetch artifact binary; encrypted files ALWAYS request `?decrypt=false`
 * so the platform gateway only sees TPX1 ciphertext, and decrypt in-browser.
 */
export async function fetchArtifactBlob(config, artifact) {
  const isEncrypted = Boolean(artifact.encrypted);
  const query = isEncrypted ? "?decrypt=false" : "";
  const path = `/v1/files/${encodeURIComponent(artifact.artifact_id)}${query}`;
  const url = `${resolveBaseUrl(config.apiBaseUrl)}${path}`;
  const t0 = performance.now();

  try {
    const resp = await fetch(url, { headers: buildHeaders(config.token) });
    if (!resp.ok) throw new Error(`拉取文件失败 (HTTP ${resp.status})`);

    const buf = await resp.arrayBuffer();
    const encryptedFlag =
      isEncrypted || resp.headers.get("X-Artifact-Encrypted") === "true";

    if (encryptedFlag) {
      if (!config.cryptoKeyB64) {
        throw new Error("该产物已加密，请在设置中填写本地解密密钥。");
      }
      const { bytes, contentType, header } = await decryptTpx1Buffer(
        buf,
        config.cryptoKid,
        config.cryptoKeyB64,
        config.cryptoPrevKeys
      );
      const mime = contentType || artifact.content_type || "application/octet-stream";
      recordApiTrace({
        method: "GET",
        path,
        status: resp.status,
        durationMs: Math.round(performance.now() - t0),
        encrypted: true,
        ok: true,
        plainRequest: { artifact_id: artifact.artifact_id, decrypt: "client-side (TPX1)" },
        wireRequest: null,
        wireResponse: { format: "TPX1", wire_bytes: buf.byteLength, header },
        plainResponse: { content_type: mime, decrypted_bytes: bytes.byteLength },
      });
      return { blob: new Blob([bytes], { type: mime }), contentType: mime, decryptedLocally: true };
    }

    const mime = artifact.content_type || resp.headers.get("Content-Type") || "application/octet-stream";
    recordApiTrace({
      method: "GET",
      path,
      status: resp.status,
      durationMs: Math.round(performance.now() - t0),
      encrypted: false,
      ok: true,
      plainRequest: { artifact_id: artifact.artifact_id },
      wireRequest: null,
      wireResponse: { content_type: mime, bytes: buf.byteLength },
      plainResponse: { content_type: mime, bytes: buf.byteLength },
    });
    return { blob: new Blob([buf], { type: mime }), contentType: mime, decryptedLocally: false };
  } catch (err) {
    recordApiTrace({
      method: "GET",
      path,
      status: 0,
      durationMs: Math.round(performance.now() - t0),
      encrypted: isEncrypted,
      ok: false,
      error: err.message,
      plainRequest: { artifact_id: artifact.artifact_id },
      wireRequest: null,
      wireResponse: null,
      plainResponse: { error: err.message },
    });
    throw err;
  }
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
