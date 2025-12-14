# VPC Configuration using AWS VPC Module
# https://registry.terraform.io/modules/terraform-aws-modules/vpc/aws/latest

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.0"

  name = "${var.project_name}-${var.environment}"
  cidr = var.vpc_cidr

  azs             = var.availability_zones
  public_subnets  = var.public_subnet_cidrs
  private_subnets = var.private_subnet_cidrs

  # Internet Gateway for public subnets
  enable_ipv6 = false

  # NAT Gateway configuration
  enable_nat_gateway     = var.enable_nat_gateway
  single_nat_gateway     = var.single_nat_gateway
  one_nat_gateway_per_az = !var.single_nat_gateway

  # DNS configuration
  enable_dns_hostnames = true
  enable_dns_support   = true

  # VPC Flow Logs
  enable_flow_log                                 = true
  create_flow_log_cloudwatch_iam_role             = true
  create_flow_log_cloudwatch_log_group            = true
  flow_log_cloudwatch_log_group_retention_in_days = var.flow_log_retention_days

  # Tags
  tags = {
    Environment = var.environment
    Project     = var.project_name
  }

  public_subnet_tags = {
    Type                                                           = "public"
    "kubernetes.io/role/elb"                                       = "1"
    "kubernetes.io/cluster/${var.project_name}-${var.environment}" = "shared"
  }

  private_subnet_tags = {
    Type                                                           = "private"
    "kubernetes.io/role/internal-elb"                              = "1"
    "kubernetes.io/cluster/${var.project_name}-${var.environment}" = "shared"
  }

  vpc_tags = {
    Name = "${var.project_name}-${var.environment}-vpc"
  }

  igw_tags = {
    Name = "${var.project_name}-${var.environment}-igw"
  }

  nat_gateway_tags = {
    Name = "${var.project_name}-${var.environment}-nat"
  }

  public_route_table_tags = {
    Name = "${var.project_name}-${var.environment}-public-rt"
  }

  private_route_table_tags = {
    Name = "${var.project_name}-${var.environment}-private-rt"
  }
}
