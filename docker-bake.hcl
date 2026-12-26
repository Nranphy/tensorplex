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

group "default" {
  targets = ["vllm", "vllm-omni"]
}

# Shared base layer built in-graph only (never pushed separately)
target "base" {
  context    = "."
  dockerfile = "base/Dockerfile"
  platforms  = [PLATFORM]
}

target "vllm" {
  context    = "."
  dockerfile = "engines/vllm/Dockerfile"
  platforms  = [PLATFORM]
  contexts = {
    base = "target:base"
  }
  args = {
    BASE_IMAGE   = "base"
    VLLM_VERSION = VLLM_VERSION
  }
  tags = ["${REGISTRY}-vllm:${TAG}"]
}

target "vllm-omni" {
  context    = "."
  dockerfile = "engines/vllm_omni/Dockerfile"
  platforms  = [PLATFORM]
  contexts = {
    base = "target:base"
  }
  args = {
    BASE_IMAGE         = "base"
    VLLM_OMNI_PIP_SPEC = VLLM_OMNI_PIP_SPEC
  }
  tags = ["${REGISTRY}-vllm-omni:${TAG}"]
}
