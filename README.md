# Tensorplex

跨平台、多模态、与云厂商解耦的 GPU 推理镜像仓库。一次构建，即可部署至 RunPod、Vast.ai、Lambda、AutoDL 或任意自建 Linux GPU 服务器，持续提供标准 HTTP API。

- **镜像与权重分离**：权重通过持久卷挂载或启动时按需拉取，绝不打包进镜像。
- **通用引擎优先**：内置 `vllm` 与 `vllm-omni`，纯环境变量即可启动。
- **安全与隐私**：默认日志脱敏，支持可选 AES-256-GCM 传输载荷与落盘产物加密。

> 架构设计、安全规范与扩展开发约定见 [AGENTS.md](AGENTS.md)。

---

## 镜像一览

使用 `docker buildx bake`（[docker-bake.hcl](docker-bake.hcl)）在构建图内复用共享基础层（[base/Dockerfile](base/Dockerfile)），**无需单独推送 `base` 镜像**，一次构建即可产出两个业务镜像：

| 镜像 | 说明 |
| --- | --- |
| `tensorplex-vllm:<TAG>` | 纯文本 LLM 推理镜像（`vLLM`，OpenAI 兼容） |
| `tensorplex-vllm-omni:<TAG>` | 全模态 / 音视频图像生成镜像（`vLLM-Omni`，如 MiniMax H3） |

---

## 快速开始

### 1. 构建镜像

直接在 GitHub Actions（**Actions → Build Images → Run workflow**）选择 `target: default`（默认同时构建并推送 `vllm` 和 `vllm-omni`），或在本地执行：

```bash
# 同时构建并推送 vllm 与 vllm-omni（自动复用内部 base 层）
bash scripts/build_and_push.sh --target default --registry ghcr.io/your-org/tensorplex --tag v0.1.0 --push

# 或仅构建单个引擎（vllm | vllm-omni）
bash scripts/build_and_push.sh --target vllm-omni --registry ghcr.io/your-org/tensorplex --tag v0.1.0 --push
```

### 2. 启动容器

按需参考 [.env.example](.env.example) 配置环境变量：

```bash
# 方式 A：不挂持久卷，启动时自动从 Hugging Face 拉取（需给足 Container Disk）
docker run --gpus all -p 8000:8000 \
  -e ENGINE_TYPE=vllm \
  -e MODEL_ID=Qwen/Qwen2.5-7B-Instruct \
  -e AUTO_DOWNLOAD_MODEL=true \
  -e API_KEY="your-strong-api-key" \
  ghcr.io/your-org/tensorplex-vllm:v0.1.0

# 方式 B：挂载持久化卷（例如 /workspace），直接加载本地权重
docker run --gpus all -p 8000:8000 \
  -v /workspace:/workspace \
  -e ENGINE_TYPE=vllm-omni \
  -e MODEL_ID=/workspace/models/MiniMax-H3 \
  -e AUTO_DOWNLOAD_MODEL=false \
  -e MODELS_DIR=/workspace/models \
  -e OUTPUT_DIR=/workspace/outputs \
  -e HF_HOME=/workspace/cache/huggingface \
  -e EXTRA_ENGINE_ARGS="--task-type fl2va --num-gpus 2" \
  -e API_KEY="your-strong-api-key" \
  ghcr.io/your-org/tensorplex-vllm-omni:v0.1.0
```

冒烟验证：

```bash
API_KEY="your-strong-api-key" bash scripts/smoke_test.sh http://127.0.0.1:8000
```

### 3. 打开内置 WebUI（React + Less）

容器启动后访问 `http(s)://<HOST>:8000/`（自动跳转到 `/ui/`），首次进入需输入 `API_KEY` 完成 Token 鉴权：
- **生成**：支持视频 / 图片 / 音频参数配置、参考图上传、异步任务轮询与即时预览。
- **成品库**：筛选、预览、下载与删除 `/v1/files` 产物。
- **客户端端到端加解密**：在「密钥设置」开启 AES-256-GCM 并填入本地 32 字节 Base64 密钥后，请求加密与 `TPX1` 密文文件解密（`?decrypt=false`）均在浏览器本地完成，密钥不上传，云平台网关不可见。

本地开发前端：
```bash
pnpm --dir webui install
pnpm --dir webui run dev
```

---

## 接口支持与调用对照

除 `/health` 与 `/ready` 外，其余接口均需携带 `Authorization: Bearer <API_KEY>`（或 `X-API-Key`）。

| 任务类型 | 普通调用 | 应用层 AES-256-GCM 加密信封 |
| --- | --- | --- |
| **纯文本对话** | `POST /v1/chat/completions`（兼容 OpenAI SDK，暂不支持 `stream: true`） | `POST /v1/infer`（`task_type: "chat"`） |
| **纯文本补全** | `POST /v1/completions`（兼容 OpenAI SDK） | `POST /v1/infer`（`task_type: "completion"`） |
| **短耗时图片 / 音频** | `POST /v1/infer` 或 `POST /v1/jobs`（`payload._endpoint` 指定引擎路由） | 同左（请求体直接发加密信封） |
| **长耗时视频 / 音视频** | 1. `POST /v1/jobs`（`task_type: "omni"`，`_endpoint: "/v1/videos"`）<br>2. `GET /v1/jobs/{job_id}` 轮询状态<br>3. `GET /v1/files/{artifact_id}` 流式下载 | 1. `POST /v1/jobs` 发加密信封<br>2. `GET /v1/jobs/{job_id}` 自动返回加密信封<br>3. `GET /v1/files/{artifact_id}` 返回 `TPX1` 密文，客户端本地解密 |

> 运维与文件管理端点：`GET /health`、`GET /ready`、`GET /v1/models`、`DELETE /v1/jobs/{job_id}`、`GET /v1/files`、`DELETE /v1/files/{artifact_id}`。严格模式：开启 `PAYLOAD_ENCRYPTION_ENABLED=true` 时拒绝明文推理请求；开启 `OUTPUT_ENCRYPTION_ENABLED=true` 时仅输出 `TPX1` 密文供客户端本地解密，平台网关不可见明文。产物默认超过 `OUTPUT_RETENTION_SECONDS`（3600 秒）自动清理。

---

## 核心配置速查

完整参数及说明见 [.env.example](.env.example)：

- **引擎与模型**：`ENGINE_TYPE`、`MODEL_ID`、`MODEL_REVISION`、`QUANTIZATION`、`EXTRA_ENGINE_ARGS`
- **按需拉取**：`AUTO_DOWNLOAD_MODEL`、`MODEL_DOWNLOAD_DIR`、`MODEL_ALLOW_PATTERNS`、`MODEL_IGNORE_PATTERNS`、`HF_TOKEN`
- **路径与产物**：`MODELS_DIR`、`OUTPUT_DIR`、`HF_HOME`、`OUTPUT_ENCRYPTION_ENABLED`、`OUTPUT_RETENTION_SECONDS`
- **安全与隐私**：`API_KEY`、`PAYLOAD_ENCRYPTION_ENABLED`、`PAYLOAD_ENCRYPTION_KID`、`PAYLOAD_ENCRYPTION_KEY_B64`、`LOG_REDACT_CONTENT`

---

## 更多文档

- [AGENTS.md](AGENTS.md) — 架构设计、安全规范与开发约定
- [.env.example](.env.example) — 全量环境变量模板
- [engines/vllm/README.md](engines/vllm/README.md) — vLLM 引擎使用说明
- [engines/vllm_omni/README.md](engines/vllm_omni/README.md) — vLLM-Omni 引擎使用说明
- [engines/_template/README.md](engines/_template/README.md) — 新增推理引擎模板
