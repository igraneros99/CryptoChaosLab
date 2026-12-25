variable "cluster_name" {
  description = "kind cluster name"
  type        = string
  default     = "cryptochaoslab"
}

variable "namespace" {
  description = "Target namespace for CryptoChaosLab workloads"
  type        = string
  default     = "cryptochaoslab"
}

variable "node_image" {
  description = "kind node image"
  type        = string
  default     = "kindest/node:v1.31.0"
}
