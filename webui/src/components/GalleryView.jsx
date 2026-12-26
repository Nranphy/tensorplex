import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  apiJson,
  fetchArtifactBlob,
  formatBytes,
  mediaCategory,
  triggerDownload,
} from "../lib/api.js";

const FILTERS = [
  { key: "all", label: "全部" },
  { key: "video", label: "视频" },
  { key: "image", label: "图片" },
  { key: "audio", label: "音频" },
];

const AUTO_LOAD_MAX_BYTES = 5 * 1024 * 1024; // Only auto-fetch small images <= 5 MB

function ArtifactCard({ item, config, onOpen, onDelete, onToast }) {
  const [media, setMedia] = useState(null); // { url, contentType }
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const urlRef = useRef(null);

  const cat = mediaCategory(media?.contentType || item.content_type);
  const shouldAutoLoad =
    cat === "image" && (!item.size_bytes || item.size_bytes <= AUTO_LOAD_MAX_BYTES);

  const loadMedia = useCallback(async () => {
    if (urlRef.current && media) return media;
    setLoading(true);
    setError("");
    try {
      const { blob, contentType } = await fetchArtifactBlob(config, item);
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      const url = URL.createObjectURL(blob);
      urlRef.current = url;
      const loaded = { url, contentType };
      setMedia(loaded);
      return loaded;
    } catch (err) {
      setError(err.message);
      throw err;
    } finally {
      setLoading(false);
    }
  }, [config, item, media]);

  useEffect(() => {
    if (shouldAutoLoad) {
      loadMedia().catch(() => {});
    }
    return () => {
      if (urlRef.current) {
        URL.revokeObjectURL(urlRef.current);
        urlRef.current = null;
      }
    };
    // Re-fetch only if artifact or decryption credentials change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    item.artifact_id,
    item.encrypted,
    shouldAutoLoad,
    config.apiBaseUrl,
    config.token,
    config.cryptoKid,
    config.cryptoKeyB64,
    config.cryptoPrevKeys,
  ]);

  useEffect(() => {
    if (!confirmDelete) return;
    const t = setTimeout(() => setConfirmDelete(false), 3000);
    return () => clearTimeout(t);
  }, [confirmDelete]);

  async function handleCardClick() {
    try {
      const loaded = await loadMedia();
      onOpen(item, loaded);
    } catch (err) {
      onToast(err.message);
    }
  }

  async function handleDownload() {
    try {
      const loaded = await loadMedia();
      triggerDownload(loaded.url, item.filename || `${item.artifact_id}.bin`);
    } catch (err) {
      onToast(err.message);
    }
  }

  function handleDeleteClick() {
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    setConfirmDelete(false);
    onDelete(item);
  }

  return (
    <article className="artifact-card">
      <div className="thumb" onClick={handleCardClick}>
        {error ? (
          <div className="empty-box">{error}</div>
        ) : loading ? (
          <span className="muted">{item.encrypted ? "拉取密文并本地解密..." : "加载中..."}</span>
        ) : !media ? (
          <div className="thumb-lazy">
            <span className="pill">{cat === "video" ? "视频" : cat === "audio" ? "音频" : "文件"}</span>
            <span className="muted">点击{item.encrypted ? "本地解密并预览" : "加载预览"}</span>
          </div>
        ) : cat === "video" ? (
          <video src={media.url} muted playsInline />
        ) : cat === "image" ? (
          <img src={media.url} alt={item.filename || item.artifact_id} />
        ) : cat === "audio" ? (
          <audio src={media.url} controls />
        ) : (
          <span className="muted">{item.content_type}</span>
        )}
      </div>

      <div className="body">
        <div className="name">{item.filename || item.artifact_id}</div>
        <div className="tags">
          <span className={`pill ${item.encrypted ? "ok" : ""}`}>
            {item.encrypted ? "E2E 本地解密" : "明文"}
          </span>
          <span>{formatBytes(item.size_bytes)}</span>
        </div>
        <div className="muted">
          {item.created_at ? new Date(item.created_at).toLocaleString() : ""}
        </div>
        <div className="btn-row">
          <button
            type="button"
            className="btn secondary"
            disabled={loading}
            onClick={handleDownload}
          >
            {loading ? "加载中..." : "下载"}
          </button>
          <button
            type="button"
            className={`btn danger ${confirmDelete ? "confirming" : ""}`}
            onClick={handleDeleteClick}
          >
            {confirmDelete ? "确认删除" : "删除"}
          </button>
        </div>
      </div>
    </article>
  );
}

export default function GalleryView({ config, onToast }) {
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(false);
  const [modal, setModal] = useState(null); // { item, media }

  const loadFiles = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiJson(config, "/v1/files", { method: "GET" });
      const list = Array.isArray(res.data) ? res.data.slice().reverse() : [];
      setItems(list);
    } catch (err) {
      onToast(err.message);
    } finally {
      setLoading(false);
    }
  }, [config, onToast]);

  useEffect(() => {
    loadFiles();
  }, [loadFiles]);

  async function handleDelete(item) {
    try {
      await apiJson(config, `/v1/files/${encodeURIComponent(item.artifact_id)}`, {
        method: "DELETE",
      });
      setItems((prev) => prev.filter((x) => x.artifact_id !== item.artifact_id));
      onToast("已删除");
    } catch (err) {
      onToast(err.message);
    }
  }

  const filtered = items.filter((item) => {
    if (filter === "all") return true;
    return mediaCategory(item.content_type) === filter;
  });

  const modalCat = modal ? mediaCategory(modal.media.contentType || modal.item.content_type) : null;

  return (
    <div>
      <div className="gallery-bar">
        <div className="segmented">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              className={filter === f.key ? "active" : ""}
              onClick={() => setFilter(f.key)}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className="btn-row">
          <span className="muted">{filtered.length} 项</span>
          <button type="button" className="btn primary" onClick={loadFiles} disabled={loading}>
            {loading ? "加载中..." : "刷新"}
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="card">
          <div className="empty-box">{loading ? "加载中..." : "暂无成品"}</div>
        </div>
      ) : (
        <div className="gallery-grid">
          {filtered.map((item) => (
            <ArtifactCard
              key={item.artifact_id}
              item={item}
              config={config}
              onOpen={(it, media) => setModal({ item: it, media })}
              onDelete={handleDelete}
              onToast={onToast}
            />
          ))}
        </div>
      )}

      {modal && (
        <div className="modal-backdrop" onClick={() => setModal(null)}>
          <div className="modal-box" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <span>
                {modal.item.filename || modal.item.artifact_id} ({formatBytes(modal.item.size_bytes)})
              </span>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn primary"
                  onClick={() =>
                    triggerDownload(
                      modal.media.url,
                      modal.item.filename || `${modal.item.artifact_id}.bin`
                    )
                  }
                >
                  下载
                </button>
                <button type="button" className="btn secondary" onClick={() => setModal(null)}>
                  关闭
                </button>
              </div>
            </div>
            <div className="modal-body">
              {modalCat === "video" ? (
                <video src={modal.media.url} controls autoPlay playsInline />
              ) : modalCat === "image" ? (
                <img src={modal.media.url} alt={modal.item.filename} />
              ) : modalCat === "audio" ? (
                <audio src={modal.media.url} controls autoPlay />
              ) : (
                <div className="empty-box">{modal.media.contentType}</div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
