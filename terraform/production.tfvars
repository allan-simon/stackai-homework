# Production Environment Configuration

# Canary variable - must match workspace name
confirm_environment = "production"

# AWS Configuration
aws_region   = "eu-west-1"
environment  = "production"
project_name = "vectordb"

# VPC Configuration
vpc_cidr           = "10.2.0.0/16" # Different CIDR from dev/staging
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.2.1.0/24", "10.2.2.0/24", "10.2.3.0/24"]
private_subnet_cidrs = ["10.2.11.0/24", "10.2.12.0/24", "10.2.13.0/24"]

# NAT Gateway Configuration
# Multiple NAT Gateways for production high availability
# One NAT Gateway per AZ for redundancy
enable_nat_gateway = true
single_nat_gateway = false # HIGH AVAILABILITY: One NAT per AZ

# Monitoring
flow_log_retention_days = 30 # 30 days retention for production compliance

# EKS Configuration
eks_cluster_version    = "1.34"
eks_log_retention_days = 30

# EKS Access Configuration
# Production: Restrict public access to office/VPN IPs
eks_public_access_enabled = true
eks_public_access_cidrs   = ["0.0.0.0/0"] # IMPORTANT: Restrict to office IPs in production
eks_api_access_cidrs      = ["0.0.0.0/0"]

# EKS Cluster Logging - All logs enabled for production
eks_cluster_log_types = ["api", "audit", "authenticator", "controllerManager", "scheduler"]

# EKS Addons
enable_ebs_csi_driver  = true
enable_nodeport_access = false

# AWS Load Balancer Controller IAM role is automatically created when EKS is enabled

# EKS Node Groups
# Production: Mixed strategy for cost optimization + reliability
# - 1 ON_DEMAND node: Baseline capacity that's always available
# - 2+ SPOT nodes: Cost-optimized capacity (up to 70% of total)
# This provides ~60% cost savings while maintaining a reliable baseline
eks_node_groups = {
  # Baseline on-demand capacity for critical workloads
  baseline = {
    instance_types = ["t3.large"]
    capacity_type  = "ON_DEMAND"
    disk_size      = 50
    desired_size   = 1
    min_size       = 1
    max_size       = 3
    labels = {
      role      = "baseline"
      lifecycle = "on-demand"
    }
    tags = {
      NodeGroup    = "baseline"
      CapacityType = "ON_DEMAND"
    }
  }

  # Spot capacity for most workloads
  spot = {
    # Instance pool: All 2 vCPU, 8 GiB RAM instances
    # Diverse pool protects against spot capacity exhaustion in any single instance family
    # If t3.large is unavailable, AWS automatically uses t3a.large, t2.large, or m5.large
    instance_types = ["t3.large", "t3a.large", "t2.large", "m5.large"]
    capacity_type  = "SPOT"
    disk_size      = 50
    desired_size   = 2
    min_size       = 2
    max_size       = 8
    labels = {
      role      = "general"
      lifecycle = "spot"
    }
    tags = {
      NodeGroup    = "spot"
      CapacityType = "SPOT"
    }
  }
}
