/**
 * In-memory API request/response inspector for E2E encrypted debugging.
 * Stores plaintext request, wire ciphertext, wire response, and decrypted response
 * strictly in JS memory (max 1000 entries) so developers can inspect traffic when
 * browser DevTools Network only shows AES-256-GCM ciphertext.
 */

const MAX_ENTRIES = 1000;
let entries = [];
let nextId = 1;
const listeners = new Set();

function notify() {
  const snapshot = entries.slice();
  for (const fn of listeners) fn(snapshot);
}

/** Truncate huge data URLs / ciphertext strings for smooth UI rendering. */
export function summarizeForView(value, depth = 0) {
  if (value === null || value === undefined) return value;
  if (typeof value === "string") {
    if (value.startsWith("data:") && value.length > 160) {
      const prefix = value.slice(0, 64);
      return `${prefix}... [${value.length} chars]`;
    }
    if (value.length > 600) {
      return `${value.slice(0, 240)}... [${value.length} chars]`;
    }
    return value;
  }
  if (depth > 6) return "[Object]";
  if (Array.isArray(value)) {
    return value.slice(0, 30).map((item) => summarizeForView(item, depth + 1));
  }
  if (typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      out[k] = summarizeForView(v, depth + 1);
    }
    return out;
  }
  return value;
}

export function recordApiTrace(entry) {
  const item = {
    id: nextId++,
    ts: new Date().toLocaleTimeString(),
    ...entry,
    plainRequest: summarizeForView(entry.plainRequest),
    wireRequest: summarizeForView(entry.wireRequest),
    wireResponse: summarizeForView(entry.wireResponse),
    plainResponse: summarizeForView(entry.plainResponse),
  };
  entries = [item, ...entries].slice(0, MAX_ENTRIES);
  notify();
  return item;
}

export function clearApiTraces() {
  entries = [];
  notify();
}

export function getApiTraces() {
  return entries.slice();
}

export function subscribeApiTraces(listener) {
  listeners.add(listener);
  listener(entries.slice());
  return () => listeners.delete(listener);
}
