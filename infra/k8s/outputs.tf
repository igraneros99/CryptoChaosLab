output "cluster_name" {
  value = kind_cluster.cryptochaoslab.name
}

output "namespace" {
  value = var.namespace
}

output "kubeconfig_path" {
  value = kind_cluster.cryptochaoslab.kubeconfig_path
}
