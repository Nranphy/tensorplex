variable "REGISTRY" {
  default = "ghcr.io/your-org/tensorplex"
}

variable "TAG" {
  default = "v0.1.0"
}

variable "PLATFORM" {
  default = "linux/amd64"
}

variable "VLLM_VERSION" {
  default = "0.6.6.post1"
}

variable "VLLM_OMNI_PIP_SPEC" {
  default = "vllm-omni"
}

# Optional registry cache repository (e.g. ghcr.io/your-org/tensorplex-cache).
# Leave empty for local builds without remote cache.
variable "CACHE_REF" {
  default = ""
}

group "default" {
  targets = ["vllm", "vllm-omni"]
}

# Pure OS/CUDA/uv/Python base layer (in-graph only, never pushed as an image)
target "base" {
  context    = "."
  dockerfile = "base/Dockerfile"
  platforms  = [PLATFORM]
  cache-from = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:base"] : []
  cache-to   = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:base,mode=max"] : []
}

# Pure static WebUI build layer (in-graph only, never pushed as an image)
target "webui" {
  context    = "."
  dockerfile = "webui/Dockerfile"
  platforms  = [PLATFORM]
  cache-from = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:webui"] : []
  cache-to   = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:webui,mode=max"] : []
}

target "vllm" {
  context    = "."
  dockerfile = "engines/vllm/Dockerfile"
  platforms  = [PLATFORM]
  contexts = {
    base  = "target:base"
    webui = "target:webui"
  }
  args = {
    BASE_IMAGE   = "base"
    WEBUI_IMAGE  = "webui"
    VLLM_VERSION = VLLM_VERSION
  }
  tags       = ["${REGISTRY}-vllm:${TAG}"]
  cache-from = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:vllm", "type=registry,ref=${CACHE_REF}:base"] : []
  cache-to   = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:vllm,mode=max"] : []
}

target "vllm-omni" {
  context    = "."
  dockerfile = "engines/vllm_omni/Dockerfile"
  platforms  = [PLATFORM]
  contexts = {
    base  = "target:base"
    webui = "target:webui"
  }
  args = {
    BASE_IMAGE         = "base"
    WEBUI_IMAGE        = "webui"
    VLLM_OMNI_PIP_SPEC = VLLM_OMNI_PIP_SPEC
  }
  tags       = ["${REGISTRY}-vllm-omni:${TAG}"]
  cache-from = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:vllm-omni", "type=registry,ref=${CACHE_REF}:base"] : []
  cache-to   = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:vllm-omni,mode=max"] : []
}
