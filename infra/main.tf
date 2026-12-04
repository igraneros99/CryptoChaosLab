terraform {
  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 3.0"
    }
  }
}

provider "docker" {}

resource "docker_network" "chaos_net" {
  name = var.chaos_net_name
}

resource "docker_container" "postgres" {
  restart = "unless-stopped"
  name  = "postgres"
  image = "postgres:16"
  env = [
    "POSTGRES_DB=ledger",
    "POSTGRES_USER=ledger",
    "POSTGRES_PASSWORD=ledger",
    "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=scram-sha-256",
  ]
  memory     = var.postgres_memory
  cpu_shares = var.postgres_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  healthcheck {
    test      = ["CMD-SHELL", "pg_isready -U ledger -d ledger"]
    interval  = "5s"
    timeout   = "5s"
    retries   = 5
    start_period = "10s"
  }
}

resource "docker_container" "pgbouncer" {
  restart = "unless-stopped"
  name  = "pgbouncer"
  image = "edoburu/pgbouncer:latest"
  env = [
    "DB_HOST=postgres",
    "DB_PORT=5432",
    "DB_USER=ledger",
    "DB_PASSWORD=ledger",
    "DB_NAME=ledger",
    "POOL_MODE=transaction",
    "MAX_CLIENT_CONN=200",
    "DEFAULT_POOL_SIZE=50",
    "AUTH_TYPE=scram-sha-256",
  ]
  memory     = var.pgbouncer_memory
  cpu_shares = var.pgbouncer_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.postgres]
}

resource "docker_container" "redis_master" {
  restart = "unless-stopped"
  name  = "redis-master"
  image = "redis:7"
  command = ["redis-server", "--appendonly", "yes", "--port", "6379"]
  memory     = var.redis_master_memory
  cpu_shares = var.redis_master_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
}

resource "docker_container" "redis_replica" {
  restart = "unless-stopped"
  name  = "redis-replica-1"
  image = "redis:7"
  command = ["redis-server", "--replicaof", "redis-master", "6379"]
  memory     = var.redis_replica_memory
  cpu_shares = var.redis_replica_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master]
}

resource "docker_container" "redis_sentinel_1" {
  restart = "unless-stopped"
  name  = "redis-sentinel-1"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 26379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica]
}

resource "docker_container" "redis_sentinel_2" {
  restart = "unless-stopped"
  name  = "redis-sentinel-2"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 26379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica]
}

resource "docker_container" "redis_sentinel_3" {
  restart = "unless-stopped"
  name  = "redis-sentinel-3"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 26379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica]
}

resource "docker_container" "toxiproxy" {
  restart = "unless-stopped"
  name  = "toxiproxy"
  image = "ghcr.io/shopify/toxiproxy:2.12.0"
  memory     = var.toxiproxy_memory
  cpu_shares = var.toxiproxy_cpu_shares
  ports {
    internal = 8474
    external = 8474
  }
  networks_advanced { name = docker_network.chaos_net.name }
}

resource "docker_container" "prometheus" {
  restart = "unless-stopped"
  name  = "prometheus"
  image = "prom/prometheus:v2.54.1"
  volumes {
    host_path      = abspath("${path.module}/prometheus/prometheus.yml")
    container_path = "/etc/prometheus/prometheus.yml"
    read_only      = true
  }
  memory     = var.prometheus_memory
  cpu_shares = var.prometheus_cpu_shares
  ports {
    internal = 9090
    external = 9090
  }
  networks_advanced { name = docker_network.chaos_net.name }
}

resource "docker_image" "api" {
  build {
    context = ".."
    dockerfile = "app/Dockerfile"
  }
  name = "crypto-ledger-api:${sha256(join("", [filesha256("${path.module}/../app/main.py"), filesha256("${path.module}/../app/ui.py"), filesha256("${path.module}/../app/worker.py"), filesha256("${path.module}/../app/models.py"), filesha256("${path.module}/../app/ledger.py"), filesha256("${path.module}/../app/requirements.txt")]))}"
}

resource "docker_container" "api_1" {
  restart = "unless-stopped"
  name  = "api-1"
  image = docker_image.api.name
  volumes {
    host_path      = abspath("${path.module}/../chaos/out")
    container_path = "/app/chaos/out"
    read_only      = true
  }
  env = [
    "DATABASE_URL=postgresql+psycopg://ledger:ledger@toxiproxy:5432/ledger",
    "REDIS_SENTINEL_HOSTS=redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379",
    "JWT_SECRET=${var.jwt_secret}",
    "ENV=${var.environment}",
  ]
  memory     = var.api_memory
  cpu_shares = var.api_cpu_shares
  networks_advanced { name = docker_network.chaos_net.name }
  depends_on = [docker_container.pgbouncer, docker_container.redis_master]
  healthcheck {
    test = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://localhost:8000/health/ready')\""]
    interval = "5s"
    timeout = "5s"
    retries = 5
    start_period = "15s"
  }
}

resource "docker_container" "api_2" {
  restart = "unless-stopped"
  name  = "api-2"
  image = docker_image.api.name
  volumes {
    host_path      = abspath("${path.module}/../chaos/out")
    container_path = "/app/chaos/out"
    read_only      = true
  }
  env = [
    "DATABASE_URL=postgresql+psycopg://ledger:ledger@toxiproxy:5432/ledger",
    "REDIS_SENTINEL_HOSTS=redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379",
    "JWT_SECRET=${var.jwt_secret}",
    "ENV=${var.environment}",
  ]
  memory     = var.api_memory
  cpu_shares = var.api_cpu_shares
  networks_advanced { name = docker_network.chaos_net.name }
  depends_on = [docker_container.pgbouncer, docker_container.redis_master]
  healthcheck {
    test = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://localhost:8000/health/ready')\""]
    interval = "5s"
    timeout = "5s"
    retries = 5
    start_period = "15s"
  }
}

resource "docker_container" "worker_1" {
  restart = "unless-stopped"
  name  = "worker-1"
  image = docker_image.api.name
  entrypoint = ["python", "-m", "app.worker"]
  env = [
    "DATABASE_URL=postgresql+psycopg://ledger:ledger@toxiproxy:5432/ledger",
    "REDIS_SENTINEL_HOSTS=redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379",
    "SETTLEMENT_QUEUE=settlement_jobs",
  ]
  memory     = var.worker_memory
  cpu_shares = var.worker_cpu_shares
  networks_advanced { name = docker_network.chaos_net.name }
  depends_on = [docker_container.pgbouncer, docker_container.redis_master]
  healthcheck {
    test      = ["CMD-SHELL", "test -f /tmp/worker.alive && [ $(( $(date +%s) - $(stat -c %Y /tmp/worker.alive) )) -lt 120 ]"]
    interval  = "30s"
    timeout   = "5s"
    retries   = 3
    start_period = "30s"
  }
}

resource "docker_container" "haproxy" {
  restart = "unless-stopped"
  name  = "haproxy"
  image = "haproxy:2.9"
  env = ["HAPROXY_ADMIN_PASSWORD=admin"]
  memory = var.haproxy_memory
  cpu_shares = var.haproxy_cpu_shares
  ports {
    internal = 8000
    external = 8000
  }
  ports {
    internal = 8404
    external = 8404
  }
  volumes {
    host_path   = abspath("${path.module}/haproxy.cfg")
    container_path = "/usr/local/etc/haproxy/haproxy.cfg"
    read_only = true
  }
  networks_advanced { name = docker_network.chaos_net.name }
  depends_on = [docker_container.api_1, docker_container.api_2]
}

resource "docker_container" "grafana" {
  restart = "unless-stopped"
  name  = "grafana"
  image = "grafana/grafana:10.4.2"
  env = [
    "GF_SECURITY_ADMIN_PASSWORD=admin",
    "GF_AUTH_ANONYMOUS_ENABLED=true",
    "GF_AUTH_ANONYMOUS_ORG_ROLE=Admin",
  ]
  memory = var.grafana_memory
  cpu_shares = var.grafana_cpu_shares
  ports {
    internal = 3000
    external = 3000
  }
  volumes {
    host_path   = abspath("${path.module}/grafana/provisioning")
    container_path = "/etc/grafana/provisioning"
    read_only = true
  }
  volumes {
    host_path   = abspath("${path.module}/grafana/dashboards")
    container_path = "/var/lib/grafana/dashboards"
    read_only = true
  }
  networks_advanced { name = docker_network.chaos_net.name }
  healthcheck {
    test = ["CMD-SHELL", "wget -qO- http://localhost:3000/api/health || curl -sf http://localhost:3000/api/health"]
    interval = "10s"
    timeout = "5s"
    retries = 10
    start_period = "30s"
  }
}

resource "docker_container" "allure" {
  restart = "unless-stopped"
  name  = "allure"
  image = "frankescobar/allure-docker-service:latest"
  env = [
    "CHECK_RESULTS_EVERY_SECONDS=3",
    "KEEP_HISTORY=1",
  ]
  memory     = var.allure_memory
  cpu_shares = var.allure_cpu_shares
  ports {
    internal = 5050
    external = 5050
  }
  volumes {
    host_path      = abspath("${path.module}/../allure-results")
    container_path = "/app/allure-results"
  }
  volumes {
    host_path      = abspath("${path.module}/../allure-report")
    container_path = "/app/default-reports"
  }
  networks_advanced { name = docker_network.chaos_net.name }
}

resource "docker_container" "allure_ui" {
  restart = "unless-stopped"
  name  = "allure-ui"
  image = "frankescobar/allure-docker-service-ui:latest"
  env = [
    "ALLURE_DOCKER_PUBLIC_API_URL=http://localhost:5050",
  ]
  memory     = var.allure_ui_memory
  cpu_shares = var.allure_ui_cpu_shares
  ports {
    internal = 5252
    external = 5252
  }
  networks_advanced { name = docker_network.chaos_net.name }
  depends_on = [docker_container.allure]
}
