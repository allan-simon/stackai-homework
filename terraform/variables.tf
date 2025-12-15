# Canary variable - must be explicitly set to prevent accidental applies
# This ensures you're using the correct -var-file for the workspace
variable "confirm_environment" {
  description = "Must match the terraform workspace name to proceed (safety check)"
  type        = string
  default     = null
  validation {
    condition     = var.confirm_environment != null
    error_message = "ERROR: confirm_environment must be set! Use: terraform plan -var-file=<workspace>.tfvars"
  }
}

variable "aws_region" {
  description = "AWS region for infrastructure deployment"
  type        = string
  default     = "eu-west-1"
}

variable "environment" {
  description = "Environment name (dev, staging, production)"
  type        = string
  default     = "dev"
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "vectordb"
}

variable "vpc_cidr" {
  description = "CIDR block for VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "List of availability zones"
  type        = list(string)
  default     = ["eu-west-1a", "eu-west-1b", "eu-west-1c"]
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24", "10.0.3.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets"
  type        = list(string)
  default     = ["10.0.11.0/24", "10.0.12.0/24", "10.0.13.0/24"]
}

variable "enable_nat_gateway" {
  description = "Enable NAT Gateway for private subnets"
  type        = bool
  default     = true
}

variable "single_nat_gateway" {
  description = "Use a single NAT Gateway for all private subnets (cost optimization for dev)"
  type        = bool
  default     = true
}

variable "flow_log_retention_days" {
  description = "VPC Flow Logs retention in days"
  type        = number
  default     = 7
}

# EKS Configuration
variable "eks_cluster_version" {
  description = "Kubernetes version for EKS cluster"
  type        = string
  default     = "1.34"
}

variable "eks_public_access_enabled" {
  description = "Enable public access to EKS cluster API endpoint"
  type        = bool
  default     = true
}

variable "eks_public_access_cidrs" {
  description = "CIDR blocks allowed to access EKS public API endpoint"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "eks_api_access_cidrs" {
  description = "CIDR blocks allowed to access EKS API"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "eks_cluster_log_types" {
  description = "List of EKS cluster log types to enable"
  type        = list(string)
  default     = ["api", "audit", "authenticator", "controllerManager", "scheduler"]
}

variable "eks_log_retention_days" {
  description = "EKS cluster logs retention in days"
  type        = number
  default     = 7
}

variable "eks_kms_key_arn" {
  description = "ARN of KMS key for EKS cluster encryption (leave empty to skip encryption)"
  type        = string
  default     = ""
}

variable "enable_ebs_csi_driver" {
  description = "Enable EBS CSI driver addon for persistent volumes"
  type        = bool
  default     = true
}

variable "enable_nodeport_access" {
  description = "Enable NodePort access from within VPC"
  type        = bool
  default     = false
}

variable "eks_addon_versions" {
  description = "Map of EKS addon versions"
  type        = map(string)
  default = {
    "vpc-cni"            = "v1.20.5-eksbuild.1"
    "coredns"            = "v1.12.4-eksbuild.1"
    "kube-proxy"         = "v1.34.1-eksbuild.2"
    "aws-ebs-csi-driver" = "v1.53.0-eksbuild.1"
  }
}

variable "eks_node_groups" {
  description = "Map of EKS node group configurations"
  type = map(object({
    instance_types = list(string)
    capacity_type  = string
    disk_size      = number
    desired_size   = number
    min_size       = number
    max_size       = number
    labels         = map(string)
    tags           = map(string)
  }))
  default = {}
}

# RDS PostgreSQL for Temporal
variable "temporal_db_instance_class" {
  description = "RDS instance class for Temporal database"
  type        = string
  default     = "db.t4g.micro"
}

variable "temporal_db_allocated_storage" {
  description = "Allocated storage for Temporal database (GB)"
  type        = number
  default     = 20
}

variable "temporal_db_max_allocated_storage" {
  description = "Maximum storage for autoscaling (GB)"
  type        = number
  default     = 100
}

variable "temporal_db_backup_retention_days" {
  description = "Number of days to retain backups"
  type        = number
  default     = 7
}

variable "temporal_db_multi_az" {
  description = "Enable multi-AZ deployment for high availability"
  type        = bool
  default     = false
}

variable "temporal_db_deletion_protection" {
  description = "Enable deletion protection for the database"
  type        = bool
  default     = false
}
