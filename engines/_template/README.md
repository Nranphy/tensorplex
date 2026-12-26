# Engine Extension Template (`engines/_template`)

新增推理后端（如 `SGLang`、`stable-diffusion.cpp`、TTS/ASR 管线）只需 3 步：

1. 复制 `engines/_template/` 为 `engines/<engine_name>/` 并实现 `runner.py` 中的 `start`、`health`、`infer`、`shutdown` 及 `create_runner(settings)`。
2. 在 `serving/core/config.py` 的 `engine_type` Literal 与 `serving/core/engine_base.py` 的 `_ENGINE_MODULE_MAP` 中注册新后端名称。
3. 按需在根目录 `Dockerfile` 补充依赖，并编写引擎 `README.md`（硬件要求、环境变量、构建命令、启动方法、调用示例、排障说明）。
