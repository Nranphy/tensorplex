/**
 * Client-side AES-256-GCM encryption & decryption via Web Crypto API.
 * Compatible with serving/core/crypto.py and serving/core/artifacts.py (TPX1).
 */

const MAGIC = [0x54, 0x50, 0x58, 0x31]; // "TPX1"
const encoder = new TextEncoder();
const decoder = new TextDecoder();

function assertWebCrypto() {
  if (!window.crypto?.subtle) {
    throw new Error("Web Crypto 不可用（需 HTTPS 或 localhost 访问）。");
  }
}

function b64ToBytes(b64) {
  const bin = atob((b64 || "").trim());
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function bytesToB64(bytes) {
  let bin = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(bin);
}

async function importAesKey(keyB64) {
  assertWebCrypto();
  const raw = b64ToBytes(keyB64);
  if (raw.byteLength !== 32) {
    throw new Error(`密钥解码后必须为 32 字节（当前 ${raw.byteLength} 字节）。`);
  }
  return window.crypto.subtle.importKey("raw", raw, { name: "AES-GCM", length: 256 }, false, [
    "encrypt",
    "decrypt",
  ]);
}

async function buildKeyring(activeKid, activeKeyB64, prevKeysJson) {
  const kid = (activeKid || "v1").trim() || "v1";
  const ring = new Map();
  ring.set(kid, await importAesKey(activeKeyB64));

  const rawPrev = (prevKeysJson || "").trim();
  if (rawPrev) {
    let parsed;
    try {
      parsed = JSON.parse(rawPrev);
    } catch {
      throw new Error("历史密钥表不是合法 JSON。");
    }
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      for (const [k, v] of Object.entries(parsed)) {
        if (typeof v === "string" && v.trim()) {
          ring.set(k, await importAesKey(v));
        }
      }
    }
  }
  return { activeKid: kid, ring };
}

export function isEncryptedEnvelope(obj) {
  return Boolean(
    obj &&
      typeof obj === "object" &&
      typeof obj.kid === "string" &&
      typeof obj.nonce === "string" &&
      typeof obj.ciphertext === "string"
  );
}

export async function encryptJson(obj, activeKid, activeKeyB64) {
  const key = await importAesKey(activeKeyB64);
  const nonce = window.crypto.getRandomValues(new Uint8Array(12));
  const plain = encoder.encode(JSON.stringify(obj));
  const cipherBuf = await window.crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, key, plain);
  return {
    kid: (activeKid || "v1").trim() || "v1",
    alg: "AES-256-GCM",
    nonce: bytesToB64(nonce),
    ciphertext: bytesToB64(new Uint8Array(cipherBuf)),
  };
}

export async function decryptJson(envelope, activeKid, activeKeyB64, prevKeysJson) {
  const { ring } = await buildKeyring(activeKid, activeKeyB64, prevKeysJson);
  const key = ring.get(envelope.kid);
  if (!key) throw new Error(`本地未找到 kid='${envelope.kid}' 对应密钥。`);
  const params = { name: "AES-GCM", iv: b64ToBytes(envelope.nonce) };
  if (envelope.aad) params.additionalData = b64ToBytes(envelope.aad);
  const plainBuf = await window.crypto.subtle.decrypt(params, key, b64ToBytes(envelope.ciphertext));
  return JSON.parse(decoder.decode(plainBuf));
}

export async function decryptTpx1Buffer(arrayBuffer, activeKid, activeKeyB64, prevKeysJson) {
  const bytes = new Uint8Array(arrayBuffer);
  if (bytes.length < 6) throw new Error("TPX1 文件长度异常。");
  for (let i = 0; i < 4; i++) {
    if (bytes[i] !== MAGIC[i]) throw new Error("文件不是有效的 TPX1 格式。");
  }
  const headerLen = (bytes[4] << 8) | bytes[5];
  const headerEnd = 6 + headerLen;
  if (headerEnd > bytes.length) throw new Error("TPX1 头部越界。");

  const header = JSON.parse(decoder.decode(bytes.subarray(6, headerEnd)));
  const { ring } = await buildKeyring(activeKid, activeKeyB64, prevKeysJson);
  const key = ring.get(String(header.kid));
  if (!key) throw new Error(`本地未找到解密文件所需的 kid='${header.kid}'。`);

  const plainBuf = await window.crypto.subtle.decrypt(
    { name: "AES-GCM", iv: b64ToBytes(header.nonce) },
    key,
    bytes.subarray(headerEnd)
  );
  return {
    bytes: new Uint8Array(plainBuf),
    contentType: header.content_type || "application/octet-stream",
    header,
  };
}
