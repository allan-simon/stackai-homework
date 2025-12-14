# ECR Repository for VectorDB Docker Images
# This repository stores Docker images built by CI/CD pipeline

resource "aws_ecr_repository" "vectordb" {
  name                 = "${var.project_name}-${var.environment}"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true # Scan images for vulnerabilities
  }

  encryption_configuration {
    encryption_type = "AES256" # AWS-managed encryption
  }

  tags = {
    Name        = "${var.project_name}-${var.environment}-ecr"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# Lifecycle policy to clean up old images (keep last 30 images)
resource "aws_ecr_lifecycle_policy" "vectordb" {
  repository = aws_ecr_repository.vectordb.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep last 30 images"
        selection = {
          tagStatus     = "any"
          countType     = "imageCountMoreThan"
          countNumber   = 30
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}

# IAM policy for GitHub Actions to push images to ECR
resource "aws_iam_user" "github_actions" {
  name = "${var.project_name}-github-actions-${var.environment}"
  path = "/system/"

  tags = {
    Name        = "${var.project_name}-github-actions-${var.environment}"
    Environment = var.environment
    Purpose     = "GitHub Actions CI/CD"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_user_policy" "github_actions_ecr" {
  name = "${var.project_name}-github-actions-ecr-${var.environment}"
  user = aws_iam_user.github_actions.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "ecr:GetAuthorizationToken"
        ]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:GetRepositoryPolicy",
          "ecr:DescribeRepositories",
          "ecr:ListImages",
          "ecr:DescribeImages",
          "ecr:BatchGetImage",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
          "ecr:PutImage"
        ]
        Resource = aws_ecr_repository.vectordb.arn
      }
    ]
  })
}

# IAM policy for GitHub Actions to deploy to EKS
resource "aws_iam_user_policy" "github_actions_eks" {
  count = var.enable_eks ? 1 : 0
  name  = "${var.project_name}-github-actions-eks-${var.environment}"
  user  = aws_iam_user.github_actions.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "eks:DescribeCluster",
          "eks:ListClusters"
        ]
        Resource = var.enable_eks ? aws_eks_cluster.main[0].arn : "*"
      }
    ]
  })
}

# Create access keys for GitHub Actions (store in GitHub Secrets)
# NOTE: This is for demo purposes. In production, use OIDC/Workload Identity instead.
resource "aws_iam_access_key" "github_actions" {
  user = aws_iam_user.github_actions.name
}

# Output the access keys (will be marked sensitive)
output "github_actions_access_key_id" {
  description = "Access Key ID for GitHub Actions (add to GitHub Secrets as AWS_ACCESS_KEY_ID)"
  value       = aws_iam_access_key.github_actions.id
  sensitive   = true
}

output "github_actions_secret_access_key" {
  description = "Secret Access Key for GitHub Actions (add to GitHub Secrets as AWS_SECRET_ACCESS_KEY)"
  value       = aws_iam_access_key.github_actions.secret
  sensitive   = true
}

# NOTE: After applying, retrieve credentials with:
# terraform output -raw github_actions_access_key_id
# terraform output -raw github_actions_secret_access_key
