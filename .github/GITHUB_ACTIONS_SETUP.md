# GitHub Actions CI/CD Setup Guide

This guide walks you through setting up GitHub Actions for automated CI/CD pipelines.

## Overview

We have 4 GitHub Actions workflows:

1. **`ci.yml`** ✅ (Already exists) - Lint, test, build on every PR/push
2. **`cd-staging.yml`** 🆕 - Deploy to staging on push to `master`
3. **`cd-production.yml`** 🆕 - Deploy to production on release tag
4. **`terraform.yml`** 🆕 - Plan/apply infrastructure changes

## Prerequisites

### 1. AWS Infrastructure

You need to have deployed the Terraform infrastructure first:

```bash
cd terraform

# For staging environment
terraform workspace new staging  # or select if exists
terraform apply -var-file="staging.tfvars"

# For production environment
terraform workspace new production
terraform apply -var-file="production.tfvars"
```

After applying, Terraform will create:
- ECR repository for Docker images
- IAM user with access keys for GitHub Actions
- EKS cluster (if enabled)

### 2. Retrieve AWS Credentials

After Terraform applies successfully, retrieve the GitHub Actions credentials:

```bash
# Make sure you're in the right workspace
terraform workspace select staging

# Get Access Key ID
terraform output -raw github_actions_access_key_id

# Get Secret Access Key
terraform output -raw github_actions_secret_access_key

# Get ECR repository name
terraform output -raw ecr_repository_name

# Get EKS cluster name (if enabled)
terraform output -raw eks_cluster_id
```

**⚠️ IMPORTANT**: Save these credentials securely! The secret access key is only shown once.

## GitHub Secrets Configuration

You need to add the following secrets to your GitHub repository:

### Navigate to GitHub Secrets

1. Go to your GitHub repository
2. Click **Settings** → **Secrets and variables** → **Actions**
3. Click **New repository secret**

### Required Secrets

Add these secrets for **each environment** (staging and production):

#### Staging Environment Secrets

| Secret Name | Value | How to Get |
|------------|-------|------------|
| `AWS_ACCESS_KEY_ID_STAGING` | Access key ID | `terraform output -raw github_actions_access_key_id` (in staging workspace) |
| `AWS_SECRET_ACCESS_KEY_STAGING` | Secret access key | `terraform output -raw github_actions_secret_access_key` (in staging workspace) |
| `AWS_REGION_STAGING` | `eu-west-1` | From your tfvars file |
| `ECR_REPOSITORY_STAGING` | ECR repo name | `terraform output -raw ecr_repository_name` (in staging workspace) |
| `EKS_CLUSTER_NAME_STAGING` | EKS cluster name | `terraform output -raw eks_cluster_id` (in staging workspace) |

#### Production Environment Secrets

| Secret Name | Value | How to Get |
|------------|-------|------------|
| `AWS_ACCESS_KEY_ID_PRODUCTION` | Access key ID | `terraform output -raw github_actions_access_key_id` (in production workspace) |
| `AWS_SECRET_ACCESS_KEY_PRODUCTION` | Secret access key | `terraform output -raw github_actions_secret_access_key` (in production workspace) |
| `AWS_REGION_PRODUCTION` | `eu-west-1` | From your tfvars file |
| `ECR_REPOSITORY_PRODUCTION` | ECR repo name | `terraform output -raw ecr_repository_name` (in production workspace) |
| `EKS_CLUSTER_NAME_PRODUCTION` | EKS cluster name | `terraform output -raw eks_cluster_id` (in production workspace) |

#### Optional Secrets

| Secret Name | Value | Purpose |
|------------|-------|---------|
| `SLACK_WEBHOOK_URL` | Webhook URL | Notifications on deployment success/failure |
| `CODECOV_TOKEN` | Codecov token | Upload coverage reports (already in ci.yml) |

## Step-by-Step Setup

### Step 1: Apply Terraform for Staging

```bash
cd terraform
terraform workspace select staging
terraform apply -var-file="staging.tfvars"
```

Wait for completion (ECR and IAM user will be created).

### Step 2: Retrieve Staging Credentials

```bash
# Stay in staging workspace
terraform output -raw github_actions_access_key_id > /tmp/staging_access_key.txt
terraform output -raw github_actions_secret_access_key > /tmp/staging_secret_key.txt
terraform output -raw ecr_repository_name > /tmp/staging_ecr.txt
terraform output -raw eks_cluster_id > /tmp/staging_eks.txt
```

### Step 3: Add Staging Secrets to GitHub

1. Go to GitHub repository → Settings → Secrets and variables → Actions
2. Add each secret:
   - `AWS_ACCESS_KEY_ID_STAGING` = contents of `/tmp/staging_access_key.txt`
   - `AWS_SECRET_ACCESS_KEY_STAGING` = contents of `/tmp/staging_secret_key.txt`
   - `AWS_REGION_STAGING` = `eu-west-1`
   - `ECR_REPOSITORY_STAGING` = contents of `/tmp/staging_ecr.txt`
   - `EKS_CLUSTER_NAME_STAGING` = contents of `/tmp/staging_eks.txt`

### Step 4: Repeat for Production

```bash
terraform workspace select production
terraform apply -var-file="production.tfvars"

# Get credentials
terraform output -raw github_actions_access_key_id > /tmp/production_access_key.txt
terraform output -raw github_actions_secret_access_key > /tmp/production_secret_key.txt
terraform output -raw ecr_repository_name > /tmp/production_ecr.txt
terraform output -raw eks_cluster_id > /tmp/production_eks.txt
```

Add these to GitHub as `*_PRODUCTION` secrets.

### Step 5: Clean Up Temporary Files

```bash
rm -f /tmp/*_access_key.txt /tmp/*_secret_key.txt /tmp/*_ecr.txt /tmp/*_eks.txt
```

**⚠️ SECURITY**: Never commit these credentials to git!

## Workflow Triggers

### CI Pipeline (ci.yml)
- **Trigger**: Every push and pull request to `master`
- **Actions**: Lint, test, build Docker image (no push)
- **Duration**: ~3-5 minutes

### CD Staging (cd-staging.yml)
- **Trigger**: Push to `master` branch
- **Actions**:
  1. Build Docker image
  2. Push to ECR (staging)
  3. Deploy to staging EKS cluster
  4. Run smoke tests
- **Duration**: ~5-8 minutes

### CD Production (cd-production.yml)
- **Trigger**: Release tag creation (e.g., `v1.0.0`)
- **Actions**:
  1. Build Docker image
  2. Push to ECR (production)
  3. **Wait for manual approval** ⏸️
  4. Deploy to production EKS cluster
  5. Run integration tests
- **Duration**: ~10-15 minutes (including approval wait)

### Terraform (terraform.yml)
- **Trigger**: Changes to `terraform/` directory
- **Actions**:
  - **On PR**: Run `terraform plan`, comment on PR
  - **On merge to master**: Run `terraform apply` (with approval)

## Testing the Setup

### Test CI Pipeline

```bash
# Make a small change and push
git checkout -b test-ci
echo "# Test" >> README.md
git add README.md
git commit -m "Test CI pipeline"
git push origin test-ci
```

Open a PR and watch the CI pipeline run.

### Test CD Staging

```bash
# Merge to master
git checkout master
git merge test-ci
git push origin master
```

Watch the staging deployment in GitHub Actions.

### Test CD Production

```bash
# Create a release tag
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin v1.0.0
```

Go to GitHub Actions and approve the production deployment.

## Troubleshooting

### Error: "Could not find credentials"

**Problem**: AWS credentials not set or incorrect.

**Solution**:
1. Verify secrets are added correctly in GitHub (no spaces, correct names)
2. Re-run the workflow

### Error: "Access denied to ECR"

**Problem**: IAM user doesn't have ECR permissions.

**Solution**:
```bash
cd terraform
terraform workspace select staging
terraform apply -var-file="staging.tfvars"  # Re-apply to update IAM policies
```

### Error: "EKS cluster not found"

**Problem**: EKS cluster not created or name mismatch.

**Solution**:
1. Check if EKS is enabled: `var.enable_eks = true` in tfvars
2. Verify cluster name: `terraform output eks_cluster_id`
3. Update GitHub secret with correct name

### Error: "kubectl: command not found"

**Problem**: kubectl not installed in GitHub Actions runner.

**Solution**: The CD workflow includes kubectl installation. Check if the step is present.

### CI pipeline is slow

**Problem**: Using GitHub-hosted runners.

**Solution**:
- Current setup uses `self-hosted` runners (faster)
- If you don't have self-hosted runners, change to `ubuntu-latest` in workflow files

## Security Best Practices

### ✅ DO:
- Use separate AWS credentials per environment (staging/production)
- Rotate access keys regularly (every 90 days)
- Enable ECR image scanning (already configured)
- Use manual approval gates for production deployments
- Store credentials only in GitHub Secrets (never in code)

### ❌ DON'T:
- Commit AWS credentials to git
- Share credentials across environments
- Use root AWS account credentials
- Skip approval gates for production
- Store credentials in workflow files

## Advanced: OIDC Authentication (Recommended)

Instead of long-lived access keys, use GitHub's OIDC provider:

```terraform
# In terraform/iam.tf (future enhancement)
resource "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"

  client_id_list = [
    "sts.amazonaws.com"
  ]

  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1"
  ]
}
```

Benefits:
- No long-lived credentials
- Automatic credential rotation
- Better security posture

## Monitoring Deployments

### View GitHub Actions Logs

1. Go to GitHub repository → **Actions**
2. Click on the workflow run
3. View logs for each step

### View Deployed Application

```bash
# Get staging endpoint
kubectl get svc vectordb-service -n default --context=staging

# Get production endpoint
kubectl get svc vectordb-service -n default --context=production
```

### Check Deployment Status

```bash
# Staging
kubectl get deployments -n default --context=staging

# Production
kubectl get deployments -n default --context=production
```

## Next Steps

After setup is complete:

1. ✅ Test CI pipeline with a PR
2. ✅ Test staging deployment on merge
3. ✅ Test production deployment with release tag
4. 📊 Set up monitoring (CloudWatch, Datadog, etc.)
5. 🔔 Configure Slack notifications
6. 📝 Document deployment process for team
7. 🔄 Set up automatic rollback on failure

## Support

If you encounter issues:

1. Check GitHub Actions logs first
2. Verify AWS credentials in GitHub Secrets
3. Confirm Terraform outputs match secrets
4. Review IAM policies in AWS Console
5. Ask in Slack channel for help

## Summary

```bash
# Quick reference
cd terraform
terraform workspace select staging
terraform apply -var-file="staging.tfvars"
terraform output -raw github_actions_access_key_id        # Add to GitHub
terraform output -raw github_actions_secret_access_key    # Add to GitHub
terraform output -raw ecr_repository_name                 # Add to GitHub
terraform output -raw eks_cluster_id                      # Add to GitHub

# Repeat for production workspace
```

✨ Once configured, your CI/CD pipeline will automatically:
- Test every PR
- Deploy to staging on merge
- Deploy to production on release (with approval)
