# vLLM-Omni Engine (`engines/vllm_omni`)

面向全模态与多阶段（图像 / 音频 / 视频 / 文本）生成模型的推理镜像。支持挂载持久化卷或启动时按需拉取权重，生成产物自动落盘到 `<OUTPUT_DIR>/vllm-omni/`（支持可选 `TPX1` 落盘加密与 TTL 自动清理）。

## 硬件要求

全模态与多阶段模型的显存/内存需求随组件数量和量化精度（BF16 / FP8 / INT8 / NVFP4 / GGUF）差异较大：
- **显存 (VRAM)**：建议按“最大单阶段权重 + KV/激活缓存 + 20% 余量”规划；若开启 CPU Offload，请至少预留 64 GB+ 系统 RAM。
- **磁盘空间**：建议 ≥ `所有阶段权重总和 × 1.5 + 30 GB 运行缓存`。

## 关键环境变量

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `ENGINE_TYPE` | `vllm-omni` | 固定为 `vllm-omni` |
| `MODEL_ID` | - | 模型 Repo ID 或本地路径（如 `/workspace/models/MiniMax-H3`） |
| `AUTO_DOWNLOAD_MODEL` | `false` | 设为 `true` 时启动前自动从 HF 拉取 |
| `MODEL_ALLOW_PATTERNS` / `MODEL_IGNORE_PATTERNS` | 空 | 按子目录/文件名过滤，只拉取所需分支权重 |
| `OMNI_STAGE_CONFIG_PATH` | 空 | 可选：挂载的多阶段配置 JSON/YAML 路径 |
| `EXTRA_ENGINE_ARGS` | 空 | 透传额外启动参数（如 `--task-type fl2va --num-gpus 2`） |
| `REQUEST_TIMEOUT_SECONDS` | `300` | 长耗时生成建议调大至 `900+` |
| `OUTPUT_ENCRYPTION_ENABLED` | `false` | 可选：落盘产物 AES-256-GCM 加密 |
| `OUTPUT_RETENTION_SECONDS` | `3600` | 产物过期自动清理时间（秒，默认 60 分钟） |

## 镜像构建

```bash
docker build -f engines/vllm_omni/Dockerfile \
  --build-arg BASE_IMAGE=ghcr.io/your-org/tensorplex-base:v0.1.0 \
  --build-arg VLLM_OMNI_PIP_SPEC="vllm-omni==<PINNED_VERSION>" \
  -t ghcr.io/your-org/tensorplex-vllm-omni:v0.1.0 .
```

## 启动容器

```bash
docker run --gpus all -p 8000:8000 \
  -v /path/to/host/data:/data \
  -e MODEL_ID="<YOUR_OMNI_MODEL_ID>" \
  -e EXTRA_ENGINE_ARGS="--task-type fl2va --num-gpus 2" \
  -e REQUEST_TIMEOUT_SECONDS=900 \
  -e API_KEY="your-strong-api-key" \
  ghcr.io/your-org/tensorplex-vllm-omni:v0.1.0
```

## 异步任务与产物下载示例

```bash
# 1. 提交长耗时生成任务
curl -X POST http://localhost:8000/v1/jobs \
  -H "Authorization: Bearer your-strong-api-key" \
  -H "Content-Type: application/json" \
  -d '{"task_type": "omni", "timeout_seconds": 900, "payload": {"_endpoint": "/v1/videos", "prompt": "..."}}'

# 2. 轮询状态，成功后从 output.artifacts[0].artifact_id 获取文件 ID
curl http://localhost:8000/v1/jobs/<JOB_ID> \
  -H "Authorization: Bearer your-strong-api-key"

# 3. 流式下载生成文件（加密文件默认实时解密返回）
curl -L http://localhost:8000/v1/files/<ARTIFACT_ID> \
  -H "Authorization: Bearer your-strong-api-key" \
  -o output.mp4
```
