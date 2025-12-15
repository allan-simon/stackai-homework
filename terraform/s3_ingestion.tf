# S3 Bucket for Document Ingestion
# Stores uploaded ZIP files during ingestion processing
# Files are automatically deleted after successful extraction by the worker

resource "aws_s3_bucket" "ingestion_uploads" {
  bucket = "${var.project_name}-${var.environment}-ingestion-uploads"

  tags = {
    Name        = "${var.project_name}-${var.environment}-ingestion-uploads"
    Environment = var.environment
    Project     = var.project_name
    Purpose     = "Document ingestion file uploads"
  }
}

# Enable versioning for data protection
resource "aws_s3_bucket_versioning" "ingestion_uploads" {
  bucket = aws_s3_bucket.ingestion_uploads.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Enable server-side encryption
resource "aws_s3_bucket_server_side_encryption_configuration" "ingestion_uploads" {
  bucket = aws_s3_bucket.ingestion_uploads.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

# Block public access
resource "aws_s3_bucket_public_access_block" "ingestion_uploads" {
  bucket = aws_s3_bucket.ingestion_uploads.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Lifecycle policy to automatically delete old files
# Files older than 7 days are deleted to prevent storage buildup
resource "aws_s3_bucket_lifecycle_configuration" "ingestion_uploads" {
  bucket = aws_s3_bucket.ingestion_uploads.id

  rule {
    id     = "delete-old-uploads"
    status = "Enabled"

    # Delete files after 7 days (safety net in case worker cleanup fails)
    expiration {
      days = 7
    }

    # Delete old versions after 1 day
    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }
}

# IAM Policy for S3 access
resource "aws_iam_policy" "ingestion_s3_access" {
  name        = "${var.project_name}-${var.environment}-ingestion-s3-access"
  description = "Policy for ingestion service to access S3 bucket for file uploads"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "s3:PutObject",
          "s3:GetObject",
          "s3:DeleteObject",
          "s3:ListBucket",
          "s3:HeadObject"
        ]
        Resource = [
          aws_s3_bucket.ingestion_uploads.arn,
          "${aws_s3_bucket.ingestion_uploads.arn}/*"
        ]
      }
    ]
  })

  tags = {
    Name        = "${var.project_name}-${var.environment}-ingestion-s3-access"
    Environment = var.environment
    Project     = var.project_name
  }
}

# IRSA (IAM Role for Service Account) for ingestion pods
# This role allows Kubernetes pods to assume an IAM role via service account
resource "aws_iam_role" "ingestion_service_account" {
  name = "${var.project_name}-${var.environment}-ingestion-sa-role"

  # Trust policy for IRSA - allows service account to assume this role
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Federated = aws_iam_openid_connect_provider.eks_oidc.arn
        }
        Action = "sts:AssumeRoleWithWebIdentity"
        Condition = {
          StringEquals = {
            "${replace(aws_eks_cluster.main.identity[0].oidc[0].issuer, "https://", "")}:sub" = "system:serviceaccount:default:ingestion-service-account"
            "${replace(aws_eks_cluster.main.identity[0].oidc[0].issuer, "https://", "")}:aud" = "sts.amazonaws.com"
          }
        }
      }
    ]
  })

  tags = {
    Name        = "${var.project_name}-${var.environment}-ingestion-sa-role"
    Environment = var.environment
    Project     = var.project_name
  }
}

# Attach S3 policy to IRSA role
resource "aws_iam_role_policy_attachment" "ingestion_s3_access" {
  policy_arn = aws_iam_policy.ingestion_s3_access.arn
  role       = aws_iam_role.ingestion_service_account.name
}
