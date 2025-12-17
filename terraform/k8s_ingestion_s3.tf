# Kubernetes resources for S3 ingestion
# Automatically applies ConfigMap and ServiceAccount with correct values

# Service Account for Ingestion with IRSA
resource "kubectl_manifest" "ingestion_service_account" {
  yaml_body = yamlencode({
    apiVersion = "v1"
    kind       = "ServiceAccount"
    metadata = {
      name      = "ingestion-service-account"
      namespace = "default"
      annotations = {
        "eks.amazonaws.com/role-arn" = aws_iam_role.ingestion_service_account.arn
      }
      labels = {
        app       = "ingestion"
        component = "service-account"
      }
    }
  })

  depends_on = [
    aws_iam_role.ingestion_service_account,
    aws_eks_cluster.main
  ]
}

# Update ConfigMap with S3 bucket name
resource "kubectl_manifest" "vectordb_config_s3" {
  yaml_body = yamlencode({
    apiVersion = "v1"
    kind       = "ConfigMap"
    metadata = {
      name      = "vectordb-config"
      namespace = "default"
      labels = {
        app       = "vectordb"
        component = "config"
      }
    }
    data = {
      # Environment
      ENVIRONMENT = "production"
      DEBUG       = "false"

      # API Settings
      API_HOST = "0.0.0.0"
      API_PORT = "8000"

      # CORS
      CORS_ORIGINS = "*"

      # Database
      DATABASE_PATH     = "/app/data/vectordb.sqlite"
      DATABASE_WAL_MODE = "true"

      # Logging
      LOG_LEVEL = "INFO"

      # Temporal Configuration
      TEMPORAL_HOST = "temporal-frontend:7233"

      # Web Service Configuration (for SDK Raft cluster support)
      # Comma-separated list of VectorDB nodes for leader discovery and failover
      VECTORDB_URL = "http://vectordb-raft-0.vectordb-raft-headless:8000,http://vectordb-raft-1.vectordb-raft-headless:8000,http://vectordb-raft-2.vectordb-raft-headless:8000"

      # VectorDB API URL for ingestion worker (same as VECTORDB_URL but used by activities.py)
      VECTORDB_API_URL = "http://vectordb-raft-0.vectordb-raft-headless:8000,http://vectordb-raft-1.vectordb-raft-headless:8000,http://vectordb-raft-2.vectordb-raft-headless:8000"

      # S3 Configuration - automatically set by Terraform
      AWS_S3_BUCKET = aws_s3_bucket.ingestion_uploads.bucket
      AWS_S3_PREFIX = "uploads/"
    }
  })

  depends_on = [
    aws_s3_bucket.ingestion_uploads,
    aws_eks_cluster.main
  ]
}

# Update Temporal Worker to use service account
resource "kubectl_manifest" "temporal_worker_deployment" {
  yaml_body = yamlencode({
    apiVersion = "apps/v1"
    kind       = "Deployment"
    metadata = {
      name      = "temporal-worker"
      namespace = "default"
      labels = {
        "app.kubernetes.io/name"       = "temporal"
        "app.kubernetes.io/instance"   = "temporal"
        "app.kubernetes.io/component"  = "worker"
        "app.kubernetes.io/part-of"    = "temporal"
        "app.kubernetes.io/managed-by" = "terraform"
      }
    }
    spec = {
      replicas = 2
      selector = {
        matchLabels = {
          "app.kubernetes.io/name"      = "temporal"
          "app.kubernetes.io/instance"  = "temporal"
          "app.kubernetes.io/component" = "worker"
        }
      }
      template = {
        metadata = {
          labels = {
            "app.kubernetes.io/name"      = "temporal"
            "app.kubernetes.io/instance"  = "temporal"
            "app.kubernetes.io/component" = "worker"
            "app.kubernetes.io/part-of"   = "temporal"
          }
        }
        spec = {
          serviceAccountName = "ingestion-service-account"
          containers = [
            {
              name            = "worker"
              image           = "730100657422.dkr.ecr.eu-west-1.amazonaws.com/vectordb-staging:staging-latest"
              imagePullPolicy = "Always"
              command         = ["uv", "run", "python", "-m", "ingestion.workflows.worker"]

              envFrom = [
                {
                  configMapRef = {
                    name = "vectordb-config"
                  }
                }
              ]

              env = [
                {
                  name = "COHERE_API_KEY"
                  valueFrom = {
                    secretKeyRef = {
                      name     = "vectordb-secrets"
                      key      = "cohere-api-key"
                      optional = true
                    }
                  }
                },
                {
                  name = "LLM_API_KEY"
                  valueFrom = {
                    secretKeyRef = {
                      name     = "vectordb-secrets"
                      key      = "llm-api-key"
                      optional = true
                    }
                  }
                }
              ]

              resources = {
                requests = {
                  memory = "512Mi"
                  cpu    = "250m"
                }
                limits = {
                  memory = "1Gi"
                  cpu    = "1000m"
                }
              }

              volumeMounts = [
                {
                  name      = "data"
                  mountPath = "/app/data"
                }
              ]
            }
          ]

          volumes = [
            {
              name = "data"
              persistentVolumeClaim = {
                claimName = "vectordb-data"
              }
            }
          ]
        }
      }
    }
  })

  depends_on = [
    kubectl_manifest.ingestion_service_account,
    kubectl_manifest.vectordb_config_s3
  ]
}
