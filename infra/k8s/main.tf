terraform {
  required_version = ">= 1.6.0"
  required_providers {
    kind = {
      source  = "tehcyx/kind"
      version = "~> 0.2.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = ">= 2.23.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = ">= 2.12.0"
    }
  }
}

provider "kind" {}

provider "kubernetes" {
  context = "kind-cryptochaoslab"
}

provider "helm" {
  kubernetes {
    config_path    = "~/.kube/config"
    config_context = "kind-cryptochaoslab"
  }
}

resource "kind_cluster" "cryptochaoslab" {
  name           = var.cluster_name
  wait_for_ready = true

  kind_config {
    kind        = "Cluster"
    api_version = "kind.x-k8s.io/v1alpha4"

    node {
      role = "control-plane"

      extra_port_mappings {
        container_port = 30080
        host_port      = 8088
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 30300
        host_port      = 3000
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 30525
        host_port      = 5252
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 30890
        host_port      = 8090
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 31000
        host_port      = 10000
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 30900
        host_port      = 9090
        protocol       = "TCP"
      }
      extra_port_mappings {
        container_port = 30526
        host_port      = 5050
        protocol       = "TCP"
      }
    }

    node {
      role = "worker"
    }

    node {
      role = "worker"
    }
  }
}

resource "helm_release" "keda" {
  name             = "keda"
  repository       = "https://kedacore.github.io/charts"
  chart            = "keda"
  namespace        = "keda"
  create_namespace = true
  wait             = true
  timeout          = 300
  depends_on = [kind_cluster.cryptochaoslab]
}

resource "helm_release" "chaos_mesh" {
  name             = "chaos-mesh"
  repository       = "https://charts.chaos-mesh.org"
  chart            = "chaos-mesh"
  namespace        = "chaos-mesh"
  create_namespace = true
  wait             = true
  timeout          = 300

  set {
    name  = "chaosDaemon.runtime"
    value = "containerd"
  }
  set {
    name  = "chaosDaemon.socketPath"
    value = "/run/containerd/containerd.sock"
  }
  set {
    name  = "dashboard.create"
    value = "false"
  }
  depends_on = [kind_cluster.cryptochaoslab]
}

resource "helm_release" "argocd" {
  name             = "argocd"
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  namespace        = "argocd"
  create_namespace = true
  wait             = true
  timeout          = 300

  values = [
    yamlencode({
      configs = {
        params = {
          "server.insecure" = true
        }
      }
      server = {
        service = {
          type         = "NodePort"
          nodePortHttp = 30890
        }
      }
      dex           = { enabled = false }
      notifications = { enabled = false }
      applicationSet = { enabled = false }
    })
  ]

  depends_on = [kind_cluster.cryptochaoslab]
}
