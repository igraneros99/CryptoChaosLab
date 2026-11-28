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
  name  = "pgbouncer"
  image = "edoburu/pgbouncer:1.21.0"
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
  name  = "redis-sentinel-1"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 6379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica_1]
}

resource "docker_container" "redis_sentinel_2" {
  name  = "redis-sentinel-2"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 6379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica_1]
}

resource "docker_container" "redis_sentinel_3" {
  name  = "redis-sentinel-3"
  image = "redis:7"
  entrypoint = ["sh", "-c"]
  command = [
    "printf 'port 6379\nsentinel resolve-hostnames yes\nsentinel announce-hostnames yes\nsentinel monitor mymaster redis-master 6379 2\nsentinel down-after-milliseconds mymaster 5000\nsentinel failover-timeout mymaster 10000\n' > /tmp/sentinel.conf && exec redis-sentinel /tmp/sentinel.conf"
  ]
  memory     = var.redis_sentinel_memory
  cpu_shares = var.redis_sentinel_cpu_shares
  networks_advanced {
    name = docker_network.chaos_net.name
  }
  depends_on = [docker_container.redis_master, docker_container.redis_replica_1]
}

resource "docker_container" "toxiproxy" {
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
  name  = "prometheus"
  image = "prom/prometheus:v2.54.1"
  memory     = var.prometheus_memory
  cpu_shares = var.prometheus_cpu_shares
  ports {
    internal = 9090
    external = 9090
  }
  networks_advanced { name = docker_network.chaos_net.name }
}
