# Temporal Helm Chart Installation
#
# This deploys Temporal using the official Helm chart with RDS PostgreSQL backend.
# The Helm chart properly supports SSL/TLS connections to RDS.

resource "helm_release" "temporal" {
  name       = "temporal"
  repository = "https://go.temporal.io/helm-charts"
  chart      = "temporal"
  version    = "0.72.0" # Latest stable version as of Dec 2025
  namespace  = "default"

  # Wait for the deployment to be ready
  wait          = true
  wait_for_jobs = true
  timeout       = 600 # 10 minutes

  # Temporal configuration values
  values = [yamlencode({
    # Disable built-in Cassandra
    cassandra = {
      enabled = false
    }

    # Disable built-in PostgreSQL (using external RDS)
    postgresql = {
      enabled = false
    }

    # Server configuration with external PostgreSQL
    server = {
      replicaCount = 1 # Single replica for staging

      # Resource limits - reduced for staging
      resources = {
        requests = {
          cpu    = "100m"
          memory = "256Mi"
        }
        limits = {
          cpu    = "300m"
          memory = "512Mi"
        }
      }

      # Persistence configuration for RDS PostgreSQL
      config = {
        persistence = {
          # Default store - main workflow data
          default = {
            driver = "sql"
            sql = {
              driver          = "postgres12"
              host            = aws_db_instance.temporal.address
              port            = 5432
              database        = "temporal"
              user            = aws_db_instance.temporal.username
              password        = random_password.temporal_db_password.result
              maxConns        = 20
              maxIdleConns    = 20
              maxConnLifetime = "1h"
              tls = {
                enabled                = true
                enableHostVerification = false # Don't verify hostname for RDS
              }
            }
          }

          # Visibility store - use same DB for staging
          visibility = {
            driver = "sql"
            sql = {
              driver          = "postgres12"
              host            = aws_db_instance.temporal.address
              port            = 5432
              database        = "temporal" # Same DB for staging
              user            = aws_db_instance.temporal.username
              password        = random_password.temporal_db_password.result
              maxConns        = 20
              maxIdleConns    = 20
              maxConnLifetime = "1h"
              tls = {
                enabled                = true
                enableHostVerification = false
              }
            }
          }
        }
      }
    }

    # Schema setup configuration
    schema = {
      setup = {
        enabled      = true
        backoffLimit = 5
      }
      update = {
        enabled      = true # Enable schema updates to apply migrations
        backoffLimit = 5
      }
    }

    # Web UI
    web = {
      enabled      = true
      replicaCount = 1
      service = {
        type = "ClusterIP"
        port = 8233
      }
      resources = {
        requests = {
          cpu    = "100m"
          memory = "128Mi"
        }
        limits = {
          cpu    = "200m"
          memory = "256Mi"
        }
      }
    }

    # Admin tools
    admintools = {
      enabled = true
    }

    # Disable monitoring components for staging to save resources
    prometheus = {
      enabled = false
    }
    grafana = {
      enabled = false
    }
    elasticsearch = {
      enabled = false
    }
  })]

  # Ensure RDS is created first
  depends_on = [
    aws_eks_cluster.main,
    aws_eks_node_group.main,
    aws_db_instance.temporal,
  ]
}
