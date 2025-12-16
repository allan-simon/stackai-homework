# Staging Environment Configuration

# Canary variable - must match workspace name (prevents accidental wrong-environment applies)
confirm_environment = "staging"

# AWS Configuration
aws_region   = "eu-west-1"
environment  = "staging"
project_name = "vectordb"

# VPC Configuration
vpc_cidr           = "10.1.0.0/16" # Different CIDR from dev
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.1.1.0/24", "10.1.2.0/24", "10.1.3.0/24"]
private_subnet_cidrs = ["10.1.11.0/24", "10.1.12.0/24", "10.1.13.0/24"]

# NAT Gateway Configuration
# Single NAT for staging to optimize costs (~$32/month savings)
enable_nat_gateway = true
single_nat_gateway = true

# Monitoring
flow_log_retention_days = 14 # 2 weeks retention for staging

# EKS Configuration
eks_cluster_version    = "1.34"
eks_log_retention_days = 14

# EKS Access Configuration
eks_public_access_enabled = true
eks_public_access_cidrs   = ["0.0.0.0/0"] # Consider restricting to office IPs
eks_api_access_cidrs      = ["0.0.0.0/0"]

# EKS Cluster Logging
eks_cluster_log_types = ["api", "audit", "authenticator", "controllerManager"]

# EKS Addons
enable_ebs_csi_driver  = true
enable_nodeport_access = false

# AWS Load Balancer Controller IAM role is automatically created when EKS is enabled

# EKS Node Groups
# Staging: 2 t3.large nodes with SPOT for cost optimization (upgraded for Temporal)
# Same rationale as dev - fault-tolerant architecture supports spot instances
eks_node_groups = {
  general = {
    # Instance pool: All 2 vCPU, 8 GiB RAM instances (upgraded from medium to large for Temporal)
    instance_types = ["t3.large", "t3a.large", "t2.large"]
    capacity_type  = "SPOT"
    disk_size      = 40
    desired_size   = 3
    min_size       = 2
    max_size       = 6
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
