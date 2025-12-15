# Workspace protection - prevent accidental apply on default workspace
locals {
  workspace_check = (
    terraform.workspace != "default" ||
    var.environment == "dev" # Allow default workspace only for dev environment
  ) ? true : tobool("ERROR: Cannot run Terraform on 'default' workspace. Use: terraform workspace select staging|production")

  # Canary check - ensure confirm_environment matches workspace
  canary_check = (
    var.confirm_environment == terraform.workspace
  ) ? true : tobool("ERROR: confirm_environment='${var.confirm_environment}' does not match workspace='${terraform.workspace}'. Use: terraform plan -var-file=${terraform.workspace}.tfvars")

  # Protect against using wrong variables for workspace
  # Each environment should have its own VPC CIDR to prevent accidental cross-environment changes
  vpc_cidr_check = (
    (terraform.workspace == "default" && var.vpc_cidr == "10.0.0.0/16") ||
    (terraform.workspace == "staging" && var.vpc_cidr == "10.1.0.0/16") ||
    (terraform.workspace == "production" && var.vpc_cidr == "10.2.0.0/16")
  ) ? true : tobool("ERROR: VPC CIDR mismatch! Use: terraform plan -var-file=${terraform.workspace}.tfvars")
}

terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
    kubectl = {
      source  = "gavinbunney/kubectl"
      version = "~> 1.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "VectorDB"
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

# Kubectl Provider Configuration
# This provider allows Terraform to apply Kubernetes manifests directly
provider "kubectl" {
  host                   = aws_eks_cluster.main.endpoint
  cluster_ca_certificate = base64decode(aws_eks_cluster.main.certificate_authority[0].data)
  load_config_file       = false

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
