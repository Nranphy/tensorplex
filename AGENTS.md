# Tensorplex — 项目设计与开发规范

本文件供人类协作者与 AI Agent 遵循，定义本仓库的架构原则、目录边界、安全规范与协作标准。

## 1. 项目定位

构建一套标准化、模块化、与具体云厂商解耦的 GPU 推理 Docker 镜像与常驻 HTTP 服务仓库，可直接部署至 RunPod、Vast.ai、Lambda、AutoDL 或任意自建 Linux GPU 服务器，对外提供 OpenAI 兼容端点、统一同步端点 `/v1/infer`、异步任务 `/v1/jobs` 与产物文件下载 `/v1/files`。

## 2. 核心架构原则

- **核心与平台解耦（一次构建，多处部署）**
  - 推理引擎、模型加载与核心业务逻辑不得硬绑定某一家云厂商的 SDK 或私有 API。
  - 所有配置均通过环境变量驱动，统一入口为 `serving/entrypoint.py`。
- **镜像与权重分离**
  - **严禁**将大模型权重直接 `COPY`、打包或构建期下载进 Docker 镜像层。
  - 权重统一通过持久化卷（`/data/models`、`HF_HOME`）挂载或由独立的 `serving/core/model_loader.py` 在运行期按需拉取。
- **通用引擎优先，预设按需配置**
  - 标准模型仅通过环境变量（`MODEL_ID`、`QUANTIZATION`、`MAX_MODEL_LEN`、`EXTRA_ENGINE_ARGS` 等）启动，不强制创建额外预设目录。
  - 当前仓库**暂不创建 `presets/` 目录**；后续若引入复杂多组件配置再按需新增。
- **引擎隔离**
  - 所有推理引擎子进程（`vLLM`、`vLLM-Omni` 等）必须绑定在 `127.0.0.1`，不直接暴露公网，不感知鉴权或加密逻辑。
- **保持克制**
  - 不引入未要求的微服务或复杂调度平台，优先保证单镜像清晰、跨平台可移植、易维护、好调试。

## 3. 目录结构与职责边界

```text
tensorplex/
├── Dockerfile                      # 统一多阶段镜像（uv + WebUI 构建 + CUDA/Python + vLLM/vLLM-Omni + tini）
├── docker-bake.hcl                 # Buildx Bake 配置（含 GHCR 层缓存）
├── engines/                        # 按推理框架划分，均实现 EngineRunner 接口
│   ├── vllm/                       # 纯文本 LLM 推理（OpenAI 兼容）
│   ├── vllm_omni/                  # 全模态 / 多阶段推理（vLLM-Omni）
│   └── _template/                  # 新增引擎扩展模板（SGLang / sd.cpp / TTS / ASR 等）
├── serving/
│   ├── entrypoint.py               # 容器入口：校验配置并启动 FastAPI 服务
│   ├── app.py                      # 常驻 FastAPI HTTP 服务（含 /ui 静态前端挂载与可选 CORS）
│   └── core/                       # 平台无关核心层
│       ├── config.py               # 环境变量配置与校验
│       ├── schemas.py              # 统一请求、响应、异步任务与加密信封 Schema
│       ├── errors.py               # 统一错误码与 OOM/Timeout/磁盘满归类
│       ├── auth.py                 # API_KEY 鉴权（恒定时间比较）
│       ├── crypto.py               # 可选 AES-256-GCM 载荷与文件加解密（支持 kid 轮换）
│       ├── logging.py              # 结构化 JSON 脱敏日志
│       ├── preflight.py            # 启动前 GPU/VRAM/RAM/多挂载盘磁盘自检
│       ├── model_loader.py         # 独立模型按需拉取层（与引擎解耦）
│       ├── artifacts.py            # 二进制产物落盘、可选 TPX1 加密与 TTL 定时清理
│       ├── jobs.py                 # 并发限流、异步任务管理、历史淘汰与优雅排空
│       └── engine_base.py          # EngineRunner 抽象基类与动态加载
├── webui/                          # React + Less + Vite 前端（pnpm 管理，Token 鉴权、生成、成品库、Web Crypto 客户端加解密）
├── tests/                          # 无 GPU 依赖的核心单元测试（crypto / artifacts / auth / logging）
├── scripts/                        # 模型下载、环境诊断、镜像构建推送、冒烟测试
├── .github/workflows/              # Lint 与按目标构建镜像
├── .env.example                    # 全量环境变量模板（严禁真实密钥）
└── Makefile                        # 常用命令快捷入口
```

## 4. 接口与稳定性规范

- **同步 vs 异步边界**：
  - 短耗时请求走同步端点（`/v1/chat/completions`、`/v1/completions`、`/v1/infer`）。
  - 长耗时图像/视频/音频生成走异步任务（`POST /v1/jobs` + `GET/DELETE /v1/jobs/{job_id}`，支持 AES-256-GCM 加密信封，历史记录按 `JOB_RETENTION_SECONDS` 与 `MAX_JOB_HISTORY` 自动淘汰）。
  - 二进制产物统一通过 `ArtifactStore` 按引擎隔离写入 `<OUTPUT_DIR>/<engine_type>/`，通过 `GET /v1/files`、`GET /v1/files/{artifact_id}`（未加密文件与 `?decrypt=false` 直接 `FileResponse` 流式返回；开启 `OUTPUT_ENCRYPTION_ENABLED=true` 时严格仅返回 `TPX1` 密文供客户端解密）、`DELETE /v1/files/{artifact_id}` 获取与管理；超过 `OUTPUT_RETENTION_SECONDS`（默认 3600 秒）自动清理（含孤儿文件）。
- **错误码**：统一使用 `serving/core/errors.py` 中定义的 `ErrorCode`（`ERR_AUTH`、`ERR_INVALID_PAYLOAD`、`ERR_DECRYPT_FAILED`、`ERR_OOM`、`ERR_TIMEOUT`、`ERR_ENGINE_CRASH`、`ERR_STORAGE_FULL` 等）。
- **生命周期与优雅退出**：
  - 提供 `/health`（存活/显存状态）与 `/ready`（就绪探针）端点。
  - 容器使用 `tini` 作为 PID 1 转发 `SIGTERM`，在 `SHUTDOWN_GRACE_SECONDS` 内拒绝新任务、排空在途任务并回收引擎子进程。
- **冷启动与缓存**：
  - 统一使用 `HF_HOME`、`HF_HUB_CACHE`、`TORCH_HOME`、`TRITON_CACHE_DIR` 管理缓存路径。
  - Dockerfile 必须清理 `apt` / `pip` 缓存，锁定基础镜像 tag 与核心依赖版本。

## 5. 安全与隐私规范

- **零硬编码凭证**：所有 `API_KEY`、`HF_TOKEN`、解密密钥仅通过环境变量或 Secret Manager 注入，严禁写入代码、Dockerfile 或镜像层；模板变量统一维护在 `.env.example`。
- **默认日志脱敏**：`LOG_REDACT_CONTENT=true` 默认开启，**禁止**向 `stdout/stderr` 打印原始 `prompt`、`messages`、输入/输出媒体内容或密钥；仅记录 `task_id`、引擎、耗时、状态码、显存与错误摘要。
- **可选应用层与落盘加密**：`serving/core/crypto.py` 实现标准 **AES-256-GCM** 对称加密，通过 `PAYLOAD_ENCRYPTION_KID` 与 `PAYLOAD_ENCRYPTION_PREVIOUS_KEYS_JSON` 支持无停机密钥轮换；加密仅存在于 `serving/core/`，不得侵入推理引擎。
- **最小权限**：容器默认以非 root 用户 `tensorplex` 运行。

## 6. 扩展新引擎的规范

新增推理后端（如 `SGLang`、`stable-diffusion.cpp`、TTS/ASR）时：
1. 复制 `engines/_template/` 为 `engines/<engine_name>/`，实现 `runner.py` 中的 `start`、`health`、`infer`、`shutdown` 及 `create_runner(settings)`。
2. 在 `serving/core/config.py`（`engine_type`）和 `serving/core/engine_base.py`（`_ENGINE_MODULE_MAP`）注册新后端。
3. 按需在根目录 `Dockerfile` 安装对应依赖，并编写引擎 `README.md`（必须包含：硬件要求、环境变量、构建命令、启动方式、调用示例及常见故障排查）。

## 7. 协作与提交规范

- **先设计后编码**：涉及架构调整或新增引擎前，先简述目录变更、数据流与配置项，确认后再编码。
- **代码完整可执行**：避免用模糊伪代码替代关键逻辑；需使用者补充的密钥或版本用 `<PLACEHOLDER>` 明确标注。
- **文档随代码同步**：每次新增引擎或调整环境变量时，同步更新 `.env.example` 与对应引擎 `README.md`。
- **提交前校验**：运行 `make test-syntax` 与 `make lint`（以及 `bash -n scripts/*.sh`）。
- **复杂模型硬件声明**：若未来新增复杂多组件模型文档，须明确标注各量化精度（BF16、FP8、INT8、NVFP4、GGUF 等）对应的最低/推荐显存（VRAM）、系统内存（RAM，含 Offload 说明）与磁盘空间（权重 + 运行缓存）。
