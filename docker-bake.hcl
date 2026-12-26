variable "REGISTRY" {
  default = "ghcr.io/your-org/tensorplex"
}

variable "TAG" {
  default = "v0.1.0"
}

variable "PLATFORM" {
  default = "linux/amd64"
}

variable "VLLM_PIP_SPEC" {
  default = "vllm==0.34.0"
}

variable "VLLM_OMNI_PIP_SPEC" {
  default = "vllm-omni==0.34.0"
}

# Optional registry cache repository (e.g. ghcr.io/your-org/tensorplex-cache).
variable "CACHE_REF" {
  default = ""
}

group "default" {
  targets = ["tensorplex"]
}

target "tensorplex" {
  context    = "."
  dockerfile = "Dockerfile"
  platforms  = [PLATFORM]
  args = {
    VLLM_PIP_SPEC      = VLLM_PIP_SPEC
    VLLM_OMNI_PIP_SPEC = VLLM_OMNI_PIP_SPEC
  }
  tags       = ["${REGISTRY}:${TAG}"]
  cache-from = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:buildcache"] : []
  cache-to   = CACHE_REF != "" ? ["type=registry,ref=${CACHE_REF}:buildcache,mode=max,compression=zstd,oci-mediatypes=true"] : []
}
