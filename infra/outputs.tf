output "chaos_net_id" { value = docker_network.chaos_net.id }
output "postgres_container" { value = docker_container.postgres.name }
output "pgbouncer_container" { value = docker_container.pgbouncer.name }
output "redis_master_container" { value = docker_container.redis_master.name }
output "redis_replica_container" { value = docker_container.redis_replica.name }
output "toxiproxy_container" { value = docker_container.toxiproxy.name }
output "prometheus_container" { value = docker_container.prometheus.name }
