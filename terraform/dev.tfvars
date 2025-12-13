# Development Environment Configuration

# AWS Configuration
aws_region = "eu-west-1"
environment = "dev"
project_name = "vectordb"

# VPC Configuration
vpc_cidr = "10.0.0.0/16"
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.0.1.0/24", "10.0.2.0/24", "10.0.3.0/24"]
private_subnet_cidrs = ["10.0.11.0/24", "10.0.12.0/24", "10.0.13.0/24"]

# NAT Gateway Configuration
# Single NAT for dev to optimize costs
enable_nat_gateway = true
single_nat_gateway = true  # COST OPTIMIZATION: Single NAT for dev

# Monitoring
flow_log_retention_days = 7  # 7 days retention for dev
