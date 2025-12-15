# Development Environment Configuration

# Canary variable - must match workspace name
confirm_environment = "dev"

# AWS Configuration
aws_region   = "eu-west-1"
environment  = "dev"
project_name = "vectordb"

# VPC Configuration
vpc_cidr           = "10.0.0.0/16"
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.0.1.0/24", "10.0.2.0/24", "10.0.3.0/24"]
private_subnet_cidrs = ["10.0.11.0/24", "10.0.12.0/24", "10.0.13.0/24"]

# NAT Gateway Configuration
# Single NAT for dev to optimize costs
enable_nat_gateway = true
single_nat_gateway = true # COST OPTIMIZATION: Single NAT for dev

# Monitoring
flow_log_retention_days = 7 # 7 days retention for dev

# EKS Configuration
eks_cluster_version    = "1.34"
eks_log_retention_days = 7

# EKS Access Configuration
eks_public_access_enabled = true
eks_public_access_cidrs   = ["0.0.0.0/0"] # Restrict in production
eks_api_access_cidrs      = ["0.0.0.0/0"]

# EKS Cluster Logging
eks_cluster_log_types = ["api", "audit", "authenticator"] # Limited for dev

# EKS Addons
# EBS CSI Driver: Enables persistent EBS volumes for Kubernetes pods
# Required for: StatefulSets with persistent storage, SQLite data persistence
# Note: A depends_on block in eks.tf ensures proper ordering (nodes ready before addon)
# Previously caused 20+ minute timeouts due to race condition, now installs in ~45s
enable_ebs_csi_driver  = true
enable_nodeport_access = false

# AWS Load Balancer Controller IAM role is automatically created when EKS is enabled
# This provides the necessary permissions for deploying the controller via Helm

# EKS Node Groups
# Dev: 2 t3.medium nodes with SPOT instances for maximum cost savings
# SPOT instances are safe here because:
# - We have multiple replicas (3 API pods, 3 Raft nodes per PLAN.md Phase 15)
# - Kubernetes auto-reschedules pods when spot instances are interrupted
# - Up to 90% cost savings vs ON_DEMAND
# - Acceptable interruption risk for dev environment
eks_node_groups = {
  general = {
    # Instance pool: All 2 vCPU, 4 GiB RAM instances
    # Using multiple types dramatically increases spot availability and reduces interruption risk
    instance_types = ["t3.medium", "t3a.medium", "t2.medium"]
    capacity_type  = "SPOT"
    disk_size      = 30
    desired_size   = 2
    min_size       = 1
    max_size       = 4
    labels = {
      role      = "general"
      lifecycle = "spot"
    }
    tags = {
      NodeGroup    = "general"
      CapacityType = "SPOT"
    }
  }
}
