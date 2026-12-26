# vLLM Engine (`engines/vllm`)

标准化纯文本大模型推理镜像，基于 `vLLM` 提供 OpenAI 兼容 HTTP API。

> **原则**：模型权重严禁打包进镜像，仅通过持久化卷（`/data` 或 `/workspace`）挂载或 `AUTO_DOWNLOAD_MODEL=true` 按需拉取。

## 硬件要求（参考）

| 量化精度 | 7B/8B 最低/推荐 VRAM | 32B 最低/推荐 VRAM | 系统 RAM | 磁盘（权重+缓存） |
| --- | --- | --- | --- | --- |
| BF16 | 16 GB / 24 GB | 72 GB / 80 GB+ | 32 GB+ | 权重体积 × 1.5 |
| FP8 | 12 GB / 16 GB | 40 GB / 48 GB | 32 GB+ | 权重体积 × 1.4 |
| INT4 (AWQ/GPTQ) | 8 GB / 12 GB | 24 GB / 32 GB | 24 GB+ | 权重体积 × 1.3 |

## 常用环境变量

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `MODEL_ID` | `Qwen/Qwen2.5-7B-Instruct` | HuggingFace Repo ID 或本地绝对路径 |
| `MODEL_REVISION` | `main` | 分支名、tag 或 commit SHA |
| `AUTO_DOWNLOAD_MODEL` | `false` | 设为 `true` 时启动前自动拉取模型 |
| `QUANTIZATION` | 空 | 如 `fp8`、`awq`、`gptq` |
| `MAX_MODEL_LEN` | `8192` | 最大上下文长度 |
| `GPU_MEMORY_UTILIZATION` | `0.90` | 显存占比上限 |
| `TENSOR_PARALLEL_SIZE` | `1` | 多卡张量并行数 |
| `EXTRA_ENGINE_ARGS` | 空 | 透传给 vLLM 的额外参数 |
| `API_KEY` | `<REPLACE_...>` | 鉴权 Key（本地调试可设 `ALLOW_UNAUTHENTICATED=true`） |
| `HF_TOKEN` | `<REPLACE_...>` | 拉取受限模型时通过 Secret 注入 |

## 镜像构建

```bash
# 1. 构建基础镜像
bash scripts/build_and_push.sh --target base --registry ghcr.io/your-org/tensorplex --tag v0.1.0

# 2. 构建 vLLM 引擎镜像
docker build -f engines/vllm/Dockerfile \
  --build-arg BASE_IMAGE=ghcr.io/your-org/tensorplex-base:v0.1.0 \
  --build-arg VLLM_VERSION=0.6.6.post1 \
  -t ghcr.io/your-org/tensorplex-vllm:v0.1.0 .
```

## 启动容器

```bash
docker run --gpus all -p 8000:8000 \
  -v /path/to/host/data:/data \
  -e MODEL_ID=Qwen/Qwen2.5-7B-Instruct \
  -e API_KEY="your-strong-api-key" \
  -e HF_TOKEN="hf_xxx" \
  ghcr.io/your-org/tensorplex-vllm:v0.1.0
```

## API 调用示例

### curl

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer your-strong-api-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "Qwen/Qwen2.5-7B-Instruct",
    "messages": [{"role": "user", "content": "Say hello in one sentence."}],
    "max_tokens": 64
  }'
```

### Python (OpenAI SDK)

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="your-strong-api-key")
resp = client.chat.completions.create(
    model="Qwen/Qwen2.5-7B-Instruct",
    messages=[{"role": "user", "content": "Say hello."}],
)
print(resp.choices[0].message.content)
```

## 常见故障排查

- **`ERR_PREFLIGHT_FAILED: API_KEY is not configured`**：请注入 `API_KEY`，或仅在本地调试时设置 `ALLOW_UNAUTHENTICATED=true`。
- **`ERR_OOM`**：降低 `MAX_MODEL_LEN`、调低 `GPU_MEMORY_UTILIZATION`（如 `0.85`），或改用 FP8 / AWQ 量化模型。
- **`ERR_STORAGE_FULL`**：检查挂载卷或临时盘可用空间，或调小 `MIN_FREE_DISK_GB`。
- **首次冷启动超时**：增大 `ENGINE_STARTUP_TIMEOUT_SECONDS` 并确认磁盘空间充足。
