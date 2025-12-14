# Helm Provider Configuration
# This provider allows Terraform to install Helm charts directly into the EKS cluster

provider "helm" {
  kubernetes {
    host                   = aws_eks_cluster.main.endpoint
    cluster_ca_certificate = base64decode(aws_eks_cluster.main.certificate_authority[0].data)

    # Authenticate using AWS CLI for EKS token
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args = [
        "eks",
        "get-token",
        "--cluster-name",
        aws_eks_cluster.main.name,
        "--region",
        var.aws_region
      ]
    }
  }
}

# AWS Load Balancer Controller Helm Release
# This installs the AWS Load Balancer Controller into the EKS cluster automatically
resource "helm_release" "aws_load_balancer_controller" {
  name       = "aws-load-balancer-controller"
  repository = "https://aws.github.io/eks-charts"
  chart      = "aws-load-balancer-controller"
  version    = "1.16.0" # Latest stable version (released November 2025)
  namespace  = "kube-system"

  # Wait for the release to be deployed successfully
  wait          = true
  wait_for_jobs = true
  timeout       = 600 # 10 minutes

  # Core configuration
  set {
    name  = "clusterName"
    value = aws_eks_cluster.main.name
  }

  set {
    name  = "region"
    value = var.aws_region
  }

  set {
    name  = "vpcId"
    value = module.vpc.vpc_id
  }

  # Service account configuration with IRSA
  set {
    name  = "serviceAccount.create"
    value = "true"
  }

  set {
    name  = "serviceAccount.name"
    value = "aws-load-balancer-controller"
  }

  set {
    name  = "serviceAccount.annotations.eks\\.amazonaws\\.com/role-arn"
    value = aws_iam_role.aws_load_balancer_controller.arn
  }

  # Resource limits for the controller pods
  set {
    name  = "resources.limits.cpu"
    value = "200m"
  }

  set {
    name  = "resources.limits.memory"
    value = "500Mi"
  }

  set {
    name  = "resources.requests.cpu"
    value = "100m"
  }

  set {
    name  = "resources.requests.memory"
    value = "200Mi"
  }

  # Enable logging
  set {
    name  = "enableShield"
    value = "false"
  }

  set {
    name  = "enableWaf"
    value = "false"
  }

  set {
    name  = "enableWafv2"
    value = "false"
  }

  # Replica count for high availability
  set {
    name  = "replicaCount"
    value = "2"
  }

  # Webhook configuration
  # Set failurePolicy to Ignore to prevent deployment failures if webhook times out
  # This is critical for CD pipelines where network delays can cause webhook timeouts
  set {
    name  = "webhookConfig.failurePolicy"
    value = "Ignore"
  }

  # Ensure the controller is deployed after the EKS cluster is ready
  # and after node groups are available
  depends_on = [
    aws_eks_cluster.main,
    aws_eks_node_group.main,
    aws_iam_role.aws_load_balancer_controller,
    aws_iam_role_policy_attachment.aws_load_balancer_controller,
  ]
}
