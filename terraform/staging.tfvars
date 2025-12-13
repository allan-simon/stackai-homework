# Staging Environment Configuration

# AWS Configuration
aws_region = "eu-west-1"
environment = "staging"
project_name = "vectordb"

# VPC Configuration
vpc_cidr = "10.1.0.0/16"  # Different CIDR from dev
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.1.1.0/24", "10.1.2.0/24", "10.1.3.0/24"]
private_subnet_cidrs = ["10.1.11.0/24", "10.1.12.0/24", "10.1.13.0/24"]

# NAT Gateway Configuration
# Single NAT for staging to optimize costs (~$32/month savings)
enable_nat_gateway = true
single_nat_gateway = true

# Monitoring
flow_log_retention_days = 14  # 2 weeks retention for staging
