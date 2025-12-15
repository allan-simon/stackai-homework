output "vpc_id" {
  description = "The ID of the VPC"
  value       = module.vpc.vpc_id
}

output "vpc_cidr" {
  description = "The CIDR block of the VPC"
  value       = module.vpc.vpc_cidr_block
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = module.vpc.public_subnets
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = module.vpc.private_subnets
}

output "nat_gateway_ids" {
  description = "List of NAT Gateway IDs"
  value       = module.vpc.natgw_ids
}

output "internet_gateway_id" {
  description = "The ID of the Internet Gateway"
  value       = module.vpc.igw_id
}

output "availability_zones" {
  description = "List of availability zones used"
  value       = module.vpc.azs
}

output "aws_region" {
  description = "AWS region"
  value       = var.aws_region
}

output "environment" {
  description = "Environment name"
  value       = var.environment
}

output "vpc_name" {
  description = "The name of the VPC"
  value       = module.vpc.name
}

output "public_route_table_ids" {
  description = "List of IDs of public route tables"
  value       = module.vpc.public_route_table_ids
}

output "private_route_table_ids" {
  description = "List of IDs of private route tables"
  value       = module.vpc.private_route_table_ids
}

# EKS Outputs
output "eks_cluster_id" {
  description = "The name/id of the EKS cluster"
  value       = aws_eks_cluster.main.id
}

output "eks_cluster_arn" {
  description = "The ARN of the EKS cluster"
  value       = aws_eks_cluster.main.arn
}

output "eks_cluster_endpoint" {
  description = "Endpoint for EKS control plane"
  value       = aws_eks_cluster.main.endpoint
}

output "eks_cluster_version" {
  description = "The Kubernetes version for the EKS cluster"
  value       = aws_eks_cluster.main.version
}

output "eks_cluster_certificate_authority_data" {
  description = "Base64 encoded certificate data required to communicate with the cluster"
  value       = aws_eks_cluster.main.certificate_authority[0].data
  sensitive   = true
}

output "eks_cluster_security_group_id" {
  description = "Security group ID attached to the EKS cluster"
  value       = aws_security_group.eks_cluster.id
}

output "eks_node_security_group_id" {
  description = "Security group ID attached to the EKS nodes"
  value       = aws_security_group.eks_nodes.id
}

output "eks_oidc_provider_arn" {
  description = "ARN of the OIDC Provider for EKS (for IRSA)"
  value       = aws_iam_openid_connect_provider.eks_oidc.arn
}

output "eks_cluster_iam_role_arn" {
  description = "IAM role ARN of the EKS cluster"
  value       = aws_iam_role.eks_cluster.arn
}

output "eks_node_group_iam_role_arn" {
  description = "IAM role ARN of the EKS node group"
  value       = aws_iam_role.eks_node_group.arn
}

output "kubectl_config_command" {
  description = "Command to configure kubectl"
  value       = "aws eks update-kubeconfig --region ${var.aws_region} --name ${aws_eks_cluster.main.name}"
}

# ECR Outputs
output "ecr_repository_url" {
  description = "URL of the ECR repository"
  value       = aws_ecr_repository.vectordb.repository_url
}

output "ecr_repository_name" {
  description = "Name of the ECR repository"
  value       = aws_ecr_repository.vectordb.name
}

output "ecr_repository_arn" {
  description = "ARN of the ECR repository"
  value       = aws_ecr_repository.vectordb.arn
}

# AWS Load Balancer Controller Outputs
output "aws_load_balancer_controller_role_arn" {
  description = "ARN of the IAM role for AWS Load Balancer Controller"
  value       = aws_iam_role.aws_load_balancer_controller.arn
}

output "aws_load_balancer_controller_role_name" {
  description = "Name of the IAM role for AWS Load Balancer Controller"
  value       = aws_iam_role.aws_load_balancer_controller.name
}

output "aws_load_balancer_controller_policy_arn" {
  description = "ARN of the IAM policy for AWS Load Balancer Controller"
  value       = aws_iam_policy.aws_load_balancer_controller.arn
}

# Temporal Infrastructure Outputs (Helm Chart)
output "temporal_deployed" {
  description = "Indicates if Temporal has been deployed via Helm"
  value       = helm_release.temporal.status == "deployed"
}

output "temporal_access_command" {
  description = "Command to access Temporal Web UI"
  value       = "kubectl port-forward svc/temporal-web 8233:8233 -n default"
}

output "temporal_frontend_endpoint" {
  description = "Temporal frontend gRPC endpoint (internal to cluster)"
  value       = "temporal-frontend.default.svc.cluster.local:7233"
}

# S3 Ingestion Storage Outputs
output "s3_ingestion_bucket_name" {
  description = "Name of the S3 bucket for ingestion file uploads"
  value       = aws_s3_bucket.ingestion_uploads.bucket
}

output "s3_ingestion_bucket_arn" {
  description = "ARN of the S3 bucket for ingestion file uploads"
  value       = aws_s3_bucket.ingestion_uploads.arn
}

output "ingestion_service_account_role_arn" {
  description = "ARN of the IAM role for ingestion service account (IRSA)"
  value       = aws_iam_role.ingestion_service_account.arn
}

output "ingestion_service_account_role_name" {
  description = "Name of the IAM role for ingestion service account"
  value       = aws_iam_role.ingestion_service_account.name
}

output "kubectl_apply_ingestion_sa_command" {
  description = "Command to apply ingestion service account with correct IAM role ARN"
  value       = "sed -i 's|PLACEHOLDER_IAM_ROLE_ARN|${aws_iam_role.ingestion_service_account.arn}|g' k8s/serviceaccount-ingestion.yaml && kubectl apply -f k8s/serviceaccount-ingestion.yaml"
}

output "kubectl_update_configmap_command" {
  description = "Command to update ConfigMap with S3 bucket name"
  value       = "sed -i 's|PLACEHOLDER_S3_BUCKET_NAME|${aws_s3_bucket.ingestion_uploads.bucket}|g' k8s/configmap.yaml && kubectl apply -f k8s/configmap.yaml"
}
