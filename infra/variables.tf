variable "chaos_net_name" { default = "chaos-net" }
variable "postgres_memory" { default = 536870912 }   # 512 MiB
variable "postgres_cpu_shares" { default = 512 }
variable "pgbouncer_memory" { default = 134217728 }   # 128 MiB
variable "pgbouncer_cpu_shares" { default = 256 }
variable "redis_master_memory" { default = 268435456 } # 256 MiB
variable "redis_master_cpu_shares" { default = 256 }
variable "redis_replica_memory" { default = 268435456 }
variable "redis_replica_cpu_shares" { default = 256 }
variable "redis_sentinel_memory" { default = 67108864 } # 64 MiB each
variable "redis_sentinel_cpu_shares" { default = 128 }
variable "toxiproxy_memory" { default = 134217728 }
variable "toxiproxy_cpu_shares" { default = 256 }
variable "prometheus_memory" { default = 536870912 }
variable "prometheus_cpu_shares" { default = 512 }
variable "api_memory" { default = 268435456 }
variable "api_cpu_shares" { default = 256 }
variable "worker_memory" { default = 134217728 }
variable "worker_cpu_shares" { default = 256 }
variable "haproxy_memory" { default = 134217728 }
variable "haproxy_cpu_shares" { default = 256 }
variable "grafana_memory" { default = 536870912 }
variable "grafana_cpu_shares" { default = 256 }

variable "allure_memory" { default = 134217728 }  # 128 MiB
variable "allure_cpu_shares" { default = 128 }

variable "jwt_secret" {
  type        = string
  description = "JWT signing secret passed to api-1/api-2 as JWT_SECRET"
  default     = "dev-only-secret-change-me"
}

variable "environment" {
  type        = string
  description = "Runtime environment (dev|prod) passed to api-1/api-2 as ENV"
  default     = "prod"
}

variable "allure_ui_memory" { default = 268435456 }  # 256 MiB
variable "allure_ui_cpu_shares" { default = 256 }
