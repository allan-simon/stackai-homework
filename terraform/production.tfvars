# Production Environment Configuration

# AWS Configuration
aws_region = "eu-west-1"
environment = "production"
project_name = "vectordb"

# VPC Configuration
vpc_cidr = "10.2.0.0/16"  # Different CIDR from dev/staging
availability_zones = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]

# Subnet Configuration
public_subnet_cidrs  = ["10.2.1.0/24", "10.2.2.0/24", "10.2.3.0/24"]
private_subnet_cidrs = ["10.2.11.0/24", "10.2.12.0/24", "10.2.13.0/24"]

# NAT Gateway Configuration
# Multiple NAT Gateways for production high availability
# One NAT Gateway per AZ for redundancy
enable_nat_gateway = true
single_nat_gateway = false  # HIGH AVAILABILITY: One NAT per AZ

# Monitoring
flow_log_retention_days = 30  # 30 days retention for production compliance
