# Terraform Backend Configuration
#
# S3 backend with native locking (no DynamoDB needed - 2025 best practice)
#
# S3 has supported native state locking since 2023, eliminating the need
# for DynamoDB in most cases.

terraform {
  backend "s3" {
    bucket  = "vectordb-terraform-state"
    key     = "infrastructure/terraform.tfstate"
    region  = "eu-west-1"
    encrypt = true
    # S3 native locking - no DynamoDB needed!
  }
}
