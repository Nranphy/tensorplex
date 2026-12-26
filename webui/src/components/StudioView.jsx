import React, { useEffect, useMemo, useRef, useState } from "react";
import { encryptJson } from "../lib/crypto.js";
import {
  apiJson,
  fetchArtifactBlob,
  formatBytes,
  mediaCategory,
  triggerDownload,
} from "../lib/api.js";
import ImageDropzone from "./ImageDropzone.jsx";

const MODES = [
  { key: "video", label: "视频", taskType: "omni", endpoint: "/v1/videos", timeout: 0, asyncJob: true },
  { key: "image", label: "图片", taskType: "omni", endpoint: "/v1/images/generations", timeout: 0, asyncJob: true },
  { key: "audio", label: "音频", taskType: "omni", endpoint: "/v1/audio/speech", timeout: 0, asyncJob: true },
  { key: "chat", label: "对话", taskType: "chat", endpoint: "/v1/chat/completions", timeout: 0, asyncJob: false },
  { key: "completion", label: "补全", taskType: "completion", endpoint: "/v1/completions", timeout: 0, asyncJob: false },
];

const STAGE_LABELS = {
  queued: "排队中",
  running: "处理中",
  denoising: "去噪生成中",
  saving: "保存产物中",
  completed: "已完成",
};

function requestNotificationPermission() {
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      Notification.requestPermission().catch(() => {});
    }
  } catch {
    // ignore browser restriction
  }
}

function sendBrowserNotification(title, body, tag) {
  try {
    if (typeof Notification === "undefined" || Notification.permission !== "granted") {
      return;
    }
    const n = new Notification(title, { body, tag: tag || "tensorplex-job" });
    n.onclick = () => {
      try {
        window.focus();
      } catch {
        // ignore
      }
      n.close();
    };
  } catch {
    // ignore browser restriction
  }
}

export default function StudioView({
  config,
  health,
  onBusyChange,
  onOpenSettings,
  onToast,
}) {
  const backendEngine = health?.engine || "vllm-omni";
  const backendModelId = health?.model_id || "";
  const serverPayloadEnc = Boolean(health?.payload_encryption_enabled);
  const serverOutputEnc = Boolean(health?.output_encryption_enabled);

  const availableModes = useMemo(() => {
    if (backendEngine === "vllm") {
      return MODES.filter((m) => m.key === "chat" || m.key === "completion");
    }
    return MODES;
  }, [backendEngine]);

  const [modeKey, setModeKey] = useState("video");
  const currentMode = useMemo(
    () => availableModes.find((m) => m.key === modeKey) || availableModes[0],
    [availableModes, modeKey]
  );

  // Auto-switch mode when connected to a vllm text-only backend
  useEffect(() => {
    if (!availableModes.some((m) => m.key === modeKey)) {
      const first = availableModes[0];
      setModeKey(first.key);
      setEndpoint(first.endpoint);
      setTimeoutSec(first.timeout);
    }
  }, [availableModes, modeKey]);

  const [endpoint, setEndpoint] = useState(currentMode.endpoint);
  const [timeoutSec, setTimeoutSec] = useState(
    health?.request_timeout_seconds ?? currentMode.timeout
  );

  // Shared / Video / Image fields
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [size, setSize] = useState("");
  const [steps, setSteps] = useState("");
  const [seed, setSeed] = useState("");
  const [duration, setDuration] = useState("");
  const [fps, setFps] = useState("");
  const [firstFrame, setFirstFrame] = useState(null);
  const [lastFrame, setLastFrame] = useState(null);

  // Audio (/v1/audio/speech) fields
  const [voice, setVoice] = useState("alloy");
  const [responseFormat, setResponseFormat] = useState("wav");
  const [speed, setSpeed] = useState("1.0");

  // Text (chat / completion) fields
  const [systemPrompt, setSystemPrompt] = useState("");
  const [maxTokens, setMaxTokens] = useState("1024");
  const [temperature, setTemperature] = useState("0.7");
  const [topP, setTopP] = useState("0.9");

  const [extraJson, setExtraJson] = useState("");

  // Execution state
  const [jobId, setJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState("idle");
  const [statusText, setStatusText] = useState("空闲");
  const [metaText, setMetaText] = useState("");
  const [progress, setProgress] = useState(null);
  const [rawRecord, setRawRecord] = useState(null);
  const [textOutput, setTextOutput] = useState("");
  const [preview, setPreview] = useState(null); // { url, contentType, artifact }
  const [submitting, setSubmitting] = useState(false);

  const pollRef = useRef(null);
  const startedAtRef = useRef(0);
  const previewUrlRef = useRef(null);

  const isBusy = submitting || jobStatus === "queued" || jobStatus === "running";
  useEffect(() => {
    onBusyChange?.(isBusy);
  }, [isBusy, onBusyChange]);

  useEffect(() => {
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
      if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    };
  }, []);

  // Compute the exact backend HTTP route matching serving/app.py
  const resolvedRoute = useMemo(() => {
    if (currentMode.asyncJob) {
      return {
        method: "POST",
        path: "/v1/jobs",
        encrypted: config.e2eEnabled,
      };
    }
    // Text endpoints: plaintext uses OpenAI-compatible route; encrypted MUST use /v1/infer
    if (config.e2eEnabled) {
      return {
        method: "POST",
        path: "/v1/infer",
        encrypted: true,
      };
    }
    return {
      method: "POST",
      path: currentMode.key === "completion" ? "/v1/completions" : "/v1/chat/completions",
      encrypted: false,
    };
  }, [currentMode, config.e2eEnabled]);

  function resetOutput() {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
    setPreview(null);
    setTextOutput("");
  }

  function stopPolling() {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    setSubmitting(false);
  }

  function handleModeSwitch(nextMode) {
    setModeKey(nextMode.key);
    setEndpoint(nextMode.endpoint);
    setTimeoutSec(nextMode.timeout);
  }

  function extractTextResult(output) {
    if (!output || typeof output !== "object") return "";
    const choice = output.choices?.[0];
    if (choice?.message?.content) return String(choice.message.content);
    if (choice?.text) return String(choice.text);
    return "";
  }

  async function renderCompleted(record, isSync = false) {
    resetOutput();
    const output = isSync && record?.output ? record.output : record?.output || record;
    const artifacts = output?.artifacts;

    if (Array.isArray(artifacts) && artifacts.length > 0) {
      const art = artifacts[0];
      setMetaText(
        `${record.job_id || record.task_id || ""} · ${record.latency_ms ?? "-"} ms · ${
          art.encrypted ? "拉取 TPX1 密文并本地解密..." : "加载产物..."
        }`
      );
      try {
        const { blob, contentType, decryptedLocally } = await fetchArtifactBlob(config, art);
        const url = URL.createObjectURL(blob);
        previewUrlRef.current = url;
        setPreview({ url, contentType, artifact: art });
        setMetaText(
          `${record.job_id || record.task_id || ""} · ${record.latency_ms ?? "-"} ms · ${
            art.filename
          } (${formatBytes(art.size_bytes)})${decryptedLocally ? " · 本地解密" : ""}`
        );
      } catch (err) {
        setMetaText(`解密/加载失败：${err.message}`);
        onToast(err.message);
      }
      return;
    }

    const b64 = output?.data?.[0]?.b64_json;
    if (b64) {
      setPreview({
        url: `data:image/png;base64,${b64}`,
        contentType: "image/png",
        artifact: null,
      });
      return;
    }

    const text = extractTextResult(output);
    if (text) {
      setTextOutput(text);
    }
  }

  function buildPayload(extra) {
    const base = {};
    if (backendModelId) base.model = backendModelId;

    if (currentMode.key === "chat") {
      const messages = [];
      if (systemPrompt.trim()) {
        messages.push({ role: "system", content: systemPrompt.trim() });
      }
      messages.push({ role: "user", content: prompt.trim() });
      return {
        ...base,
        messages,
        max_tokens: Number(maxTokens) || 1024,
        temperature: Number(temperature),
        top_p: Number(topP),
        ...extra,
      };
    }

    if (currentMode.key === "completion") {
      return {
        ...base,
        prompt: prompt.trim(),
        max_tokens: Number(maxTokens) || 1024,
        temperature: Number(temperature),
        top_p: Number(topP),
        ...extra,
      };
    }

    if (currentMode.key === "audio") {
      return {
        _endpoint: endpoint.trim(),
        ...base,
        input: prompt.trim(),
        voice: voice.trim() || "alloy",
        response_format: responseFormat.trim() || "wav",
        speed: Number(speed) || 1.0,
        ...extra,
      };
    }

    // Video / Image via vllm-omni
    const mediaPayload = {
      _endpoint: endpoint.trim(),
      ...base,
      prompt: prompt.trim(),
      ...extra,
    };
    if (negativePrompt.trim()) mediaPayload.negative_prompt = negativePrompt.trim();
    if (size.trim()) mediaPayload.size = size.trim();
    if (steps) mediaPayload.num_inference_steps = Number(steps);
    if (seed) mediaPayload.seed = Number(seed);
    if (currentMode.key === "video") {
      if (duration) mediaPayload.seconds = Number(duration);
      if (fps) mediaPayload.fps = Number(fps);
      if (firstFrame) mediaPayload.image = firstFrame;
      if (lastFrame) mediaPayload.last_image = lastFrame;
    } else if (firstFrame) {
      mediaPayload.image = firstFrame;
    }
    return mediaPayload;
  }

  function startPolling(id) {
    stopPolling();
    setSubmitting(true);

    const tick = async () => {
      try {
        const elapsed = Math.floor((Date.now() - startedAtRef.current) / 1000);
        const record = await apiJson(config, `/v1/jobs/${encodeURIComponent(id)}`, {
          method: "GET",
          headers: config.e2eEnabled ? { "X-Encrypt-Response": "true" } : {},
        });
        setRawRecord(record);
        const prog = record?.progress && typeof record.progress === "object" ? record.progress : null;
        setProgress(prog);

        const pctNum = typeof prog?.percent === "number" ? Math.max(0, Math.min(100, prog.percent)) : null;
        const stepPart =
          typeof prog?.step === "number" && typeof prog?.total_steps === "number"
            ? ` · ${prog.step}/${prog.total_steps}`
            : "";
        const etaPart = prog?.eta ? ` · 剩余 ${prog.eta}` : "";
        setMetaText(`${record.job_id} · ${record.status} · ${elapsed}s${stepPart}${etaPart}`);

        if (record.status === "queued" || record.status === "running") {
          setJobStatus(record.status);
          if (pctNum !== null) {
            setStatusText(`生成中 ${pctNum}%`);
          } else {
            setStatusText(record.status === "running" ? `生成中 ${elapsed}s` : `排队中 ${elapsed}s`);
          }
          return;
        }

        stopPolling();
        setJobStatus(record.status);
        if (record.status === "succeeded") {
          setProgress({ stage: "completed", percent: 100 });
          setStatusText("完成");
          sendBrowserNotification(
            "Tensorplex 任务完成",
            `${currentMode.label}生成已完成（耗时 ${elapsed}s）`,
            record.job_id
          );
          onToast(`${currentMode.label}生成完成`);
          await renderCompleted(record, false);
        } else {
          setStatusText(record.status === "cancelled" ? "已取消" : "失败");
          const errMsg = record?.error?.message || "任务执行失败";
          if (record.status !== "cancelled") {
            sendBrowserNotification("Tensorplex 任务失败", errMsg, record.job_id);
          }
          if (record?.error?.message) onToast(record.error.message);
        }
      } catch (err) {
        stopPolling();
        setJobStatus("failed");
        setStatusText("轮询异常");
        setMetaText(err.message);
        sendBrowserNotification("Tensorplex 任务异常", err.message, id);
      }
    };

    tick();
    pollRef.current = setInterval(tick, 2500);
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!prompt.trim()) return;

    let extra = {};
    if (extraJson.trim()) {
      try {
        extra = JSON.parse(extraJson);
      } catch {
        onToast("附加参数 JSON 格式错误");
        return;
      }
    }

    if (config.e2eEnabled && !config.cryptoKeyB64) {
      onToast("已开启客户端加密，请先在「密钥设置」填写 32 字节 Base64 密钥");
      onOpenSettings?.();
      return;
    }

    const payload = buildPayload(extra);
    const parsedTimeout = Number(timeoutSec);
    const timeoutVal = Number.isFinite(parsedTimeout) && parsedTimeout >= 0 ? parsedTimeout : 0;

    requestNotificationPermission();

    try {
      setSubmitting(true);
      setJobStatus("queued");
      setProgress({ stage: "queued" });
      setStatusText(currentMode.asyncJob ? "提交中" : "推理中");
      resetOutput();

      if (currentMode.asyncJob) {
        // POST /v1/jobs (JobCreateRequest or AES-256-GCM EncryptedEnvelope)
        const reqObj = {
          task_type: currentMode.taskType,
          timeout_seconds: timeoutVal,
          payload,
        };
        const body = config.e2eEnabled
          ? await encryptJson(reqObj, config.cryptoKid, config.cryptoKeyB64)
          : reqObj;

        const record = await apiJson(config, "/v1/jobs", {
          method: "POST",
          body: JSON.stringify(body),
          plainRequest: reqObj,
        });
        setJobId(record.job_id);
        setRawRecord(record);
        startedAtRef.current = Date.now();
        startPolling(record.job_id);
        return;
      }

      // Synchronous text inference:
      // - Encrypted -> POST /v1/infer (EncryptedEnvelope of InferenceRequest)
      // - Plaintext -> POST /v1/chat/completions or /v1/completions
      const t0 = Date.now();
      let resp;
      if (config.e2eEnabled) {
        const inferReq = {
          task_type: currentMode.taskType,
          timeout_seconds: timeoutVal,
          payload,
        };
        const envelope = await encryptJson(inferReq, config.cryptoKid, config.cryptoKeyB64);
        resp = await apiJson(config, "/v1/infer", {
          method: "POST",
          body: JSON.stringify(envelope),
          plainRequest: inferReq,
        });
      } else {
        resp = await apiJson(config, resolvedRoute.path, {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }

      const elapsedMs = Date.now() - t0;
      setSubmitting(false);
      setJobStatus("succeeded");
      setProgress({ stage: "completed", percent: 100 });
      setStatusText("完成");
      setRawRecord(resp);
      setMetaText(
        `${resolvedRoute.path}${config.e2eEnabled ? " (AES-256-GCM)" : ""} · ${
          resp.latency_ms ?? elapsedMs
        } ms`
      );
      sendBrowserNotification(
        "Tensorplex 任务完成",
        `${currentMode.label}请求已完成（${resp.latency_ms ?? elapsedMs} ms）`
      );
      await renderCompleted(resp, true);
    } catch (err) {
      stopPolling();
      setJobStatus("failed");
      setStatusText("失败");
      setMetaText(err.message);
      sendBrowserNotification("Tensorplex 任务失败", err.message);
      onToast(err.message);
    }
  }

  async function handleCancel() {
    if (!jobId) return;
    try {
      await apiJson(config, `/v1/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
      stopPolling();
      setJobStatus("cancelled");
      setStatusText("已取消");
    } catch (err) {
      onToast(err.message);
    }
  }

  async function handleDeleteArtifact() {
    if (!preview?.artifact) return;
    try {
      await apiJson(
        config,
        `/v1/files/${encodeURIComponent(preview.artifact.artifact_id)}`,
        { method: "DELETE" }
      );
      resetOutput();
      onToast("已删除服务端文件");
    } catch (err) {
      onToast(err.message);
    }
  }

  const needKeyWarning =
    (serverPayloadEnc || serverOutputEnc) && !config.cryptoKeyB64;

  const badgeClass =
    jobStatus === "succeeded"
      ? "pill ok"
      : jobStatus === "failed" || jobStatus === "cancelled"
        ? "pill err"
        : jobStatus === "queued" || jobStatus === "running"
          ? "pill warn"
          : "pill";

  const cat = preview ? mediaCategory(preview.contentType) : null;

  return (
    <div className="studio-grid">
      <form className="card" onSubmit={handleSubmit}>
        <div className="card-head">
          <h2>推理参数</h2>
          <div className="segmented">
            {availableModes.map((m) => (
              <button
                key={m.key}
                type="button"
                className={currentMode.key === m.key ? "active" : ""}
                onClick={() => handleModeSwitch(m)}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>

        {needKeyWarning && (
          <div className="notice-bar">
            <span>服务端已开启加密，请先配置本地 32 字节 Base64 密钥。</span>
            <button type="button" className="btn secondary" onClick={onOpenSettings}>
              去配置
            </button>
          </div>
        )}

        <div className="route-bar">
          <span className="pill">{resolvedRoute.method} {resolvedRoute.path}</span>
          <span className={`pill ${resolvedRoute.encrypted ? "ok" : ""}`}>
            {resolvedRoute.encrypted ? "AES-256-GCM 信封" : "明文 JSON"}
          </span>
          {currentMode.asyncJob && (
            <span className="muted">引擎路由: {endpoint}</span>
          )}
        </div>

        {currentMode.asyncJob && (
          <div className="row-2">
            <label className="field">
              <span>引擎内部路由（_endpoint）</span>
              <input
                type="text"
                value={endpoint}
                onChange={(e) => setEndpoint(e.target.value)}
                required
              />
            </label>
            <label className="field">
              <span>超时（秒）</span>
              <input
                type="number"
                min="10"
                max="7200"
                value={timeoutSec}
                onChange={(e) => setTimeoutSec(e.target.value)}
              />
            </label>
          </div>
        )}

        {currentMode.key === "chat" && (
          <label className="field">
            <span>System Prompt（可选）</span>
            <input
              type="text"
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
            />
          </label>
        )}

        <label className="field">
          <span>{currentMode.key === "audio" ? "输入文本（input）" : "Prompt"}</span>
          <textarea
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            required
          />
        </label>

        {(currentMode.key === "video" || currentMode.key === "image") && (
          <>
            <label className="field">
              <span>Negative Prompt</span>
              <input
                type="text"
                value={negativePrompt}
                onChange={(e) => setNegativePrompt(e.target.value)}
              />
            </label>

            <div className="row-3">
              <label className="field">
                <span>尺寸（size）</span>
                <input
                  type="text"
                  value={size}
                  onChange={(e) => setSize(e.target.value)}
                  placeholder={currentMode.key === "video" ? "1280x768" : "1024x1024"}
                />
              </label>
              <label className="field">
                <span>Steps</span>
                <input
                  type="number"
                  min="1"
                  max="200"
                  value={steps}
                  onChange={(e) => setSteps(e.target.value)}
                />
              </label>
              <label className="field">
                <span>Seed</span>
                <input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(e.target.value)}
                />
              </label>
            </div>

            {currentMode.key === "video" && (
              <div className="row-2-eq">
                <label className="field">
                  <span>时长（seconds，可选）</span>
                  <input
                    type="number"
                    inputMode="numeric"
                    min="1"
                    max="60"
                    value={duration}
                    onChange={(e) => setDuration(e.target.value)}
                    placeholder="5"
                  />
                </label>
                <label className="field">
                  <span>帧率（fps，可选）</span>
                  <input
                    type="number"
                    inputMode="numeric"
                    min="1"
                    max="60"
                    value={fps}
                    onChange={(e) => setFps(e.target.value)}
                    placeholder="24"
                  />
                </label>
              </div>
            )}

            {currentMode.key === "video" ? (
              <div className="row-2-eq">
                <ImageDropzone
                  label="首帧 / 参考图（image，可选）"
                  value={firstFrame}
                  onChange={setFirstFrame}
                />
                <ImageDropzone
                  label="尾帧（last_image，可选）"
                  value={lastFrame}
                  onChange={setLastFrame}
                />
              </div>
            ) : (
              <ImageDropzone
                label="参考图（image，可选）"
                value={firstFrame}
                onChange={setFirstFrame}
              />
            )}
          </>
        )}

        {currentMode.key === "audio" && (
          <div className="row-3">
            <label className="field">
              <span>音色（voice）</span>
              <input
                type="text"
                value={voice}
                onChange={(e) => setVoice(e.target.value)}
              />
            </label>
            <label className="field">
              <span>格式（response_format）</span>
              <input
                type="text"
                value={responseFormat}
                onChange={(e) => setResponseFormat(e.target.value)}
              />
            </label>
            <label className="field">
              <span>语速（speed）</span>
              <input
                type="number"
                step="0.1"
                min="0.25"
                max="4.0"
                value={speed}
                onChange={(e) => setSpeed(e.target.value)}
              />
            </label>
          </div>
        )}

        {(currentMode.key === "chat" || currentMode.key === "completion") && (
          <div className="row-3">
            <label className="field">
              <span>max_tokens</span>
              <input
                type="number"
                min="1"
                max="32768"
                value={maxTokens}
                onChange={(e) => setMaxTokens(e.target.value)}
              />
            </label>
            <label className="field">
              <span>temperature</span>
              <input
                type="number"
                step="0.1"
                min="0"
                max="2"
                value={temperature}
                onChange={(e) => setTemperature(e.target.value)}
              />
            </label>
            <label className="field">
              <span>top_p</span>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={topP}
                onChange={(e) => setTopP(e.target.value)}
              />
            </label>
          </div>
        )}

        <label className="field">
          <span>附加参数 JSON（合并进 payload）</span>
          <textarea
            rows={2}
            value={extraJson}
            onChange={(e) => setExtraJson(e.target.value)}
            placeholder="{}"
          />
        </label>

        <div className="btn-row">
          <button type="submit" className="btn primary lg" disabled={submitting}>
            {submitting ? "执行中..." : currentMode.asyncJob ? "提交异步任务" : "发送请求"}
          </button>
          {submitting && currentMode.asyncJob && jobId && (
            <button type="button" className="btn danger" onClick={handleCancel}>
              取消
            </button>
          )}
        </div>
      </form>

      <div className="card">
        <div className="card-head">
          <h2>结果预览</h2>
          <span className={badgeClass}>{statusText}</span>
        </div>

        {metaText && <div className="meta-bar">{metaText}</div>}

        {(jobStatus === "queued" || jobStatus === "running") && (
          <div className="progress-card">
            <div className="progress-head">
              <span>
                {STAGE_LABELS[progress?.stage] || "生成中"}
                {typeof progress?.step === "number" && typeof progress?.total_steps === "number"
                  ? ` · ${progress.step} / ${progress.total_steps} 步`
                  : ""}
              </span>
              <span className="progress-right">
                {typeof progress?.percent === "number" ? `${Math.round(progress.percent)}%` : ""}
                {progress?.eta ? ` · 预计剩余 ${progress.eta}` : ""}
              </span>
            </div>
            <div className="progress-track">
              {typeof progress?.percent === "number" ? (
                <div
                  className="progress-fill"
                  style={{ width: `${Math.max(0, Math.min(100, progress.percent))}%` }}
                />
              ) : (
                <div className="progress-fill indeterminate" />
              )}
            </div>
          </div>
        )}

        <div className="stage">
          {textOutput ? (
            <pre className="text-output">{textOutput}</pre>
          ) : !preview ? (
            <div className="empty-box">暂无结果</div>
          ) : cat === "video" ? (
            <video src={preview.url} controls playsInline />
          ) : cat === "image" ? (
            <img src={preview.url} alt="output" />
          ) : cat === "audio" ? (
            <audio src={preview.url} controls />
          ) : (
            <div className="empty-box">{preview.contentType}</div>
          )}
        </div>

        {textOutput && (
          <div className="btn-row">
            <button
              type="button"
              className="btn secondary"
              onClick={() => {
                navigator.clipboard?.writeText(textOutput);
                onToast("已复制");
              }}
            >
              复制文本
            </button>
          </div>
        )}

        {preview?.artifact && (
          <div className="btn-row">
            <button
              type="button"
              className="btn primary"
              onClick={() => triggerDownload(preview.url, preview.artifact.filename)}
            >
              下载
            </button>
            <button type="button" className="btn danger" onClick={handleDeleteArtifact}>
              删除
            </button>
          </div>
        )}

        {rawRecord && (
          <details className="json-details">
            <summary>响应详情</summary>
            <pre>{JSON.stringify(rawRecord, null, 2)}</pre>
          </details>
        )}
      </div>
    </div>
  );
}
