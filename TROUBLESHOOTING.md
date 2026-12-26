# Tensorplex 故障排查与 GPU 调优指南（Troubleshooting）

本文档汇总实际部署与压测中针对**不同 GPU 架构、卡数、存储区域、模型格式与超时机制**踩过的真实问题及标准解法，便于后续切换机型或模型时快速排障。

---

## 1. 按 GPU 架构与型号的适配与踩坑

### 1.1 Blackwell 数据中心卡（B200 180GB / B300 288GB，SM100）

- **坑 1：默认 `TRTLLM_ATTN` 缺少 `nvcc` 报错**
  - **典型报错**：
    ```text
    Defaulting to diffusion attention backend TRTLLM_ATTN (datacenter Blackwell sm_100, head_dim 128)
    ...
    /bin/sh: 1: /usr/local/cuda/bin/nvcc: not found
    FAILED: [code=127] .../cached_ops/fmha_gen/...
    ```
  - **原因**：`vllm-omni` 在 Blackwell SM100 上默认自动选择 `TRTLLM_ATTN`（FlashInfer JIT 后端），首次推理时会调用 `/usr/local/cuda/bin/nvcc` 现场编译 CUDA 内核；而标准瘦身镜像基于 `nvidia/cuda:...-runtime`，不含 `nvcc`。
  - **解法**：
    - **生产推荐**：若长期使用 B200/B300，建议将 `Dockerfile` 基础镜像改为 `nvidia/cuda:...-devel`（含 `nvcc`，镜像体积增加约 3 GB），使用 `vllm-omni` 默认的 `TRTLLM_ATTN`，或先测试 `DIFFUSION_ATTENTION_BACKEND=FLASH_ATTN` 是否支持当前镜像的 SM100。
    - **仅限临时绕过**：设置 `DIFFUSION_ATTENTION_BACKEND=TORCH_SDPA` 可免 `nvcc` 启动，但见下方“坑 2”的性能风险。

- **坑 2：`DIFFUSION_ATTENTION_BACKEND=TORCH_SDPA` 在 B200 上推理异常缓慢**
  - **实际现象**：
    - 1× NVIDIA B200（180 GB）全量常驻 `MiniMax-H3/FL2VA`（显存约 135 GB，无 Offload），配置 `DIFFUSION_ATTENTION_BACKEND=TORCH_SDPA` 与 `EXTRA_ENGINE_ARGS="--vae-use-tiling"` 后，单个 50 步视频生成请求持续运行 **25 分钟以上仍未完成**（作为对照，2× A100-80GB 走 `FLASH_ATTN` + DLO 也仅需约 12 分钟）。
    - 运行至 25 分钟时进容器检查 `nvidia-smi`：GPU 利用率 `100%`、功耗 `644W / 1000W`、温度 `40°C`、`P0` 满频，且 `ps aux` 中**已无任何 `ptxas` / `gcc` / `ninja` 编译进程**（可排除“一直卡在编译”的可能）。
    - 日志在请求开始时出现过一次 `[rank0] torch._dynamo hit config.recompile_limit (8)`（位于 `minimax_h3_blocks.py:832`）。
  - **推测原因（待在带实时进度条的新镜像上进一步验证）**：
    1. **`TORCH_SDPA` 在 SM100 上静默回退到慢速 `MATH` 实现**：PyTorch 的 `F.scaled_dot_product_attention` 若在 SM100 或特定 head_dim / mask 条件下未命中 FlashAttention / cuDNN 融合核，会静默回退到未融合的 `MATH` 矩阵算子；视频 DiT 序列长度极长（数万 token），会导致单步耗时成倍暴增，但外部监控仍表现为 GPU 100% 与高功耗。
    2. **`torch.compile` 命中 `recompile_limit (8)` 后局部退回 Eager**：关键模块重编译次数达到上限后失去图融合加速。
    3. **单卡未拆分序列（`usp=1`）**：相较 2× A100 使用 `--usp 2` 分摊 Attention 计算，单卡需独自承担完整序列长度的计算量。
  - **排查与建议**：
    - 务必使用已修复进度条缓冲的镜像，观察**前 1～2 步的单步耗时（`s/it`）**，一旦发现单步超过预期（如 >20 秒/步）立即止损，避免在高价卡上盲等。
    - B200 上不要将 `TORCH_SDPA` 作为正式推理后端；优先测试 `FLASH_ATTN` 或换 `cuda-devel` 基础镜像启用原生 `TRTLLM_ATTN`。

- **单卡 B200 启动参数注意**：
  - 单卡 180 GB 可直接全量常驻，**务必清空双卡并行与 Offload 参数**（如 `--usp 2`、`--text-encoder-tp-size 2`、`--enable-distributed-layerwise-offload`），仅保留：
    ```env
    EXTRA_ENGINE_ARGS="--vae-use-tiling"
    ```

---

### 1.2 Hopper / Ada / Blackwell 工作站卡（H100 / H200 / L40S / RTX 4090 / 5090 / RTX PRO 6000，SM89 / SM90 / SM120）

- **特性**：原生支持 FP8 Tensor Core（Blackwell 还支持 FP4）。
- **省显存与提速建议**：
  - 可直接在原版 BF16 权重上设置 `QUANTIZATION=fp8` 开启加载期在线量化（DiT 主干显存近似砍半，文本编码器与 VAE 保持原精度）。
  - **1× H200（141 GB）**：配合 `QUANTIZATION=fp8` 可免 Offload 全量驻留。
  - **1× H100（80 GB）/ 1× RTX PRO 6000（96 GB）**：跑 135 GB 级模型需配合 `--enable-cpu-offload`（要求主机 RAM ≥ 128 GB）。
  - **1× RTX 4090（24 GB）/ 1× L40S（48 GB）**：适合轻量模型（如 `Wan-AI/Wan2.1-T2V-1.3B-Diffusers`、`Wan-AI/Wan2.2-TI2V-5B-Diffusers`、`Tongyi-MAI/Z-Image-Turbo`），无需 Offload。

---

### 1.3 Ampere 老架构卡（A100 80GB / A40 48GB / A6000 48GB / RTX 3090 24GB，SM80 / SM86）

- **坑 1：不支持原生 FP8 Tensor Core**
  - **症状**：加载 ModelOpt FP8 权重或设置 `QUANTIZATION=fp8` 时算子报错或显著降速。
  - **解法**：A100/A40 上跑原版 BF16；如需在线量化，使用 `QUANTIZATION=int8`（SM80+ 原生支持 W8A8 INT8）。
- **坑 2：2× A100-80GB 跑 135 GB 级视频模型（如 MiniMax-H3）显存与速度平衡**
  - 必须开启序列并行 + Offload + 分块 VAE 解码，否则单卡 80 GB 会 OOM：
    ```env
    EXTRA_ENGINE_ARGS="--usp 2 --ring 1 --text-encoder-tp-size 2 --enable-distributed-layerwise-offload --vae-parallel-mode tile --vae-use-tiling --vae-patch-parallel-size 2"
    ```
  - **性能预期**：开启 DLO 后每步去噪需经 PCIe 搬运权重，2× A100 上 50 步约 12 分钟（~14.6 秒/步）；如想更快可在前端适当降低 `num_inference_steps`（如 30 步约 7 分钟），或升级到单卡 H200 / B200 免 Offload。
- **坑 3：DLO 模式下带图输入触发 `weight of shape [0]`**
  - **典型报错**：
    ```text
    RuntimeError: Expected weight to be of same shape as normalized_shape, but got weight of shape [0] and normalized_shape = [1152]
    ```
  - **原因**：`--enable-distributed-layerwise-offload`（DLO）会把未激活层在 GPU 上置为 `shape=[0]` 空壳，推理时由 Hook 搬入。若前一次请求中途异常导致状态未回滚，或版本对多模态视觉编码器（如 Qwen3-VL `hidden_size=1152`）Hook 存在兼容问题，就会触发该错误。
  - **解法**：重启容器恢复干净状态；若稳定复现，将 `--enable-distributed-layerwise-offload` 替换为模型级 `--enable-cpu-offload`。

---

## 2. 按 GPU 数量（单卡 vs 多卡）的参数切换注意

切换卡数时**必须同步检查 `EXTRA_ENGINE_ARGS`**，否则启动直接报错或显存异常：

| 卡数 | 正确写法 | 常见误用 |
| :--- | :--- | :--- |
| **1 张卡（单卡）** | 去掉所有并行参数，仅保留如 `--vae-use-tiling`（显存不够时加 `--enable-cpu-offload`） | 沿用双卡模板里的 `--usp 2`、`--text-encoder-tp-size 2`、`--vae-patch-parallel-size 2` 导致启动失败 |
| **2 张卡（双卡）** | `--usp 2 --ring 1 --text-encoder-tp-size 2 --vae-parallel-mode tile --vae-use-tiling --vae-patch-parallel-size 2`（显存紧张时加 `--enable-distributed-layerwise-offload` 或 `--enable-cpu-offload`） | 误用纯文本参数 `--tensor-parallel-size 2` 代替 Diffusion 序列并行 `--usp 2` |

---

## 3. 超时与冷启动问题

### 3.1 常见超时报错

1. **启动加载超时（600s）**：
   - `TimeoutError: Orchestrator did not become ready within 600s`（上游 `vllm-omni` 默认 `--init-timeout 600 --stage-init-timeout 600`）
   - `vllm-omni failed to become ready within 600s`（Tensorplex `ENGINE_STARTUP_TIMEOUT_SECONDS`）
2. **长视频推理中途强杀（600s）**：
   - `DLO DP collective wave timed out after 600.0s; shutting down the worker group`（上游 `vllm-omni` 默认 `VLLM_OMNI_DLO_DP_WAVE_TIMEOUT=600.0`）
   - 触发后 Stage-0 Worker 组会退出，`/health` 变为 `503`，必须重启容器才能恢复。

### 3.2 标准解法

- **`v0.1.6+`（推荐）**：
  - `ENGINE_STARTUP_TIMEOUT_SECONDS` 与 `REQUEST_TIMEOUT_SECONDS` 默认均为 `0`（不限制）。
  - `engines/vllm_omni/runner.py` 在 `0` 时会自动给上游注入 `--init-timeout 86400`、`--stage-init-timeout 86400`、`VLLM_OMNI_DLO_DP_WAVE_TIMEOUT=86400`、`VLLM_OMNI_VIDEO_SYNC_TIMEOUT=86400`，**无需在环境变量或 `EXTRA_ENGINE_ARGS` 中手动配置任何超时**。
- **旧版本（`v0.1.5` 及以前）**：需同时设置 `ENGINE_STARTUP_TIMEOUT_SECONDS=1800`、`REQUEST_TIMEOUT_SECONDS=1800`、`VLLM_OMNI_DLO_DP_WAVE_TIMEOUT=1800`，并在 `EXTRA_ENGINE_ARGS` 加 `--init-timeout 1800 --stage-init-timeout 1800`。

---

## 4. 模型目录与量化仓库踩坑

1. **`HFValidationError: Repo id must be in the form 'repo_name' or 'namespace/repo_name'`**
   - **原因**：本地路径不存在（常见于大小写拼错如 `Minimax-H3` vs `MiniMax-H3`，或多了不存在的子目录如 `/FL2VA`），`vllm-omni` 找不到本地目录便回退当成 Hugging Face Repo ID 解析。
   - **解法**：确认路径精确存在且包含 `model_index.json`。
2. **`ValueError: Model '...' did not resolve to a registered Omni pipeline or a supported diffusion model`**
   - **原因**：多子任务仓库（如 `MiniMaxAI/MiniMax-H3` 下分 `FL2VA/`、`Ref2VA/`）的根目录没有 `model_index.json`。
   - **解法**：将 `MODEL_ID` 指向具体子目录（如 `/workspace/models/MiniMax-H3/FL2VA`）。
3. **第三方/厂商量化仓库缺文件或变体不全**
   - 例如 `nvidia/MiniMax-H3-FP8` 官方 README 明确只含纯文生视频（T2VA），不含 `FL2VA`/`Ref2VA`，且缺少 `vllm-omni` 读取的 `fastvideo_inference.json`（会报 `FileNotFoundError: .../fastvideo_inference.json`）。
   - **建议**：优先使用原版官方权重 + `vllm-omni` 加载期在线量化（`QUANTIZATION=fp8` / `int8`）。

---

## 5. 存储、跨区读盘与模型下载踩坑

1. **跨洲挂载 Global Volume 读盘极慢**
   - 实测同一份美国区 Global Volume：美东机房（`US-MD-1`）读速约 **250–300 MB/s**；欧洲机房（`EU-SE-1`）跌至 **30–40 MB/s**（慢近 8 倍）。
   - **建议**：部署 GPU Pod 时优先选择与存储同洲/同区机房（如美东/北美），尽量避开跨大西洋/跨太平洋机房。
2. **用廉价 CPU Pod 下载模型时触发 OOM 静默退出**
   - **原因**：小规格 CPU Pod 容器 cgroup 内存仅 4–8 GB，`huggingface_hub` 默认的 `hf_xet` 高并发（`HF_XET_HIGH_PERFORMANCE=1` + `max_workers=8`）缓存极易打满内存被内核 OOM Killer 直接杀掉且无 Python 报错。
   - **解法**：下载时设置 `HF_HUB_DISABLE_XET=1` 与 `max_workers=2`（或使用流式 HTTP 分块下载 + 断点续传）；务必将 `HF_HOME` 指向持久化盘而非只有 5–10 GB 的容器根盘 `/`。
3. **下载中断后残留大体积 `.cache`**
   - 中断续传后模型目录下可能遗留数 GB～数十 GB 的 `.cache` `.incomplete` 分片，下载校验完成后可执行 `rm -rf <model_dir>/.cache` 释放持久化盘空间。

---

## 6. 镜像构建与运行环境踩坑

1. **`RuntimeError: Failed to find C compiler`**
   - **原因**：Triton 与 `torch.compile` 首次推理需动态编译内核，容器缺少 `gcc` / `g++` / `ninja`。
   - **解法**：已在 `Dockerfile` 安装 `build-essential` 与 `ninja-build`（`v0.1.5+`）。因容器默认以非 root 用户 `tensorplex` 运行，无法在运行中 `apt-get install`，系统依赖必须在 `Dockerfile` 构建期安装。
2. **`AttributeError: module 'vllm.device_allocator.cumem' has no attribute 'unmap_and_release'`**
   - **原因**：`vllm` 与 `vllm-omni` 主次版本不一致（如 `0.36.0` vs `0.34.0`）。
   - **解法**：在 `Dockerfile` 中严格锁定两者为同一主次版本（如 `vllm==0.34.0` 与 `vllm-omni==0.34.0`），并在构建期执行 `python -c "import vllm, vllm_omni"` 冒烟校验。
3. **`FileNotFoundError: [Errno 2] No such file or directory: 'vllm'`**
   - **原因**：`vllm` 可执行文件位于 `/opt/venv/bin/vllm`，而某些启动方式未将该路径加入 `PATH`。
   - **解法**：已在 `engines/vllm_omni/runner.py` 通过 `Path(sys.executable).with_name("vllm")` 优先解析虚拟环境内的绝对路径。
4. **`v0.1.6` 推理进度条始终停在 `0/50` 且容器日志无输出（已在后续版本修复）**
   - **现象**：任务运行期间 GPU 100% 满载，但 `/v1/jobs/{id}` 返回的 `progress` 一直停在 `0/50`、`updated_at` 不更新，容器日志中也看不到 `1/50`、`2/50` 等进度，极易误判为一直卡在首次编译或进程死锁。
   - **原因**：
     1. `engines/vllm_omni/runner.py` 原先以默认缓冲（`bufsize=-1`）创建 `stderr=subprocess.PIPE` 并调用 `stream.read(4096)`；Python 的 `BufferedReader.read(4096)` 会阻塞到凑满整整 4096 字节才返回，而 50 步 `tqdm` 输出总计仅约 3000 字节，导致所有进度被憋在缓冲区里。
     2. `tqdm` 输出为前置 `\r`、无尾随 `\r`/`\n`，原分段逻辑会导致最新一步滞后 1 步才被解析。
   - **解法**：`subprocess.Popen` 改为 `bufsize=0`，读取线程改用 `stream.read1(4096)` 即时吐出数据，并对末尾未换行的 `buf` 立即做去重解析（正则要求 ETA 后带 `,` 或 `]` 防止半截字节误解析）。
