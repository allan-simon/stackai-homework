# Temporal Infrastructure for Kubernetes
#
# ⚠️ DEMO CONFIGURATION - NOT FOR PRODUCTION USE ⚠️
#
# This Temporal setup uses SQLite for simplicity in demo/interview contexts.
#
# For production environments, you should:
# 1. Use the official Temporal Helm chart (https://github.com/temporalio/helm-charts)
# 2. Use PostgreSQL, MySQL, or Cassandra as the backend (NOT SQLite)
# 3. Deploy multiple replicas with proper clustering and load balancing
# 4. Use external managed database services (e.g., AWS RDS)
# 5. Configure proper monitoring, alerting, and observability
#
# This setup deploys our custom Temporal manifests that use:
# - SQLite for Temporal's internal state (demo only)
# - StatefulSet for the Temporal server (1 replica)
# - Deployment for Temporal workers (2 replicas)

# Data source to read and parse Temporal manifests
# The kubectl provider can handle multi-document YAML files
data "kubectl_file_documents" "temporal_server" {
  content = file("${path.module}/../k8s/temporal-server.yaml")
}

data "kubectl_file_documents" "temporal_worker" {
  content = file("${path.module}/../k8s/temporal-worker.yaml")
}

# Apply Temporal Server manifests
# This includes: StatefulSet, headless Service, and ClusterIP Service
resource "kubectl_manifest" "temporal_server" {
  for_each  = data.kubectl_file_documents.temporal_server.manifests
  yaml_body = each.value

  # Wait for resources to be ready
  wait = true

  # Override wait fields for better control
  wait_for_rollout = true

  # Ensure dependencies are met
  depends_on = [
    aws_eks_cluster.main,
    aws_eks_node_group.main,
    helm_release.aws_load_balancer_controller,
  ]
}

# Apply Temporal Worker Deployment
resource "kubectl_manifest" "temporal_worker" {
  for_each  = data.kubectl_file_documents.temporal_worker.manifests
  yaml_body = each.value

  # Wait for the Deployment to be ready
  wait             = true
  wait_for_rollout = true

  # Worker depends on Temporal server being available
  depends_on = [
    kubectl_manifest.temporal_server,
  ]
}
