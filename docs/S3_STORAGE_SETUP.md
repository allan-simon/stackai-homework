# S3 Storage Setup for Document Ingestion

This document explains the S3 storage infrastructure for document ingestion in AWS EKS.

## Overview

The document ingestion service uses S3 for storing uploaded ZIP files during processing. This replaces the shared filesystem approach and enables horizontal scaling of ingestion workers.

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  Ingestion  │────▶│  S3 Bucket   │◀────│   Worker    │
│  API Pod    │     │   (uploads)  │     │    Pods     │
└─────────────┘     └──────────────┘     └─────────────┘
       │                                         │
       └─────────────────┬───────────────────────┘
                         │
                  ┌──────▼───────┐
                  │  IAM Role    │
                  │   (IRSA)     │
                  └──────────────┘
```

### Components

1. **S3 Bucket** (`terraform/s3_ingestion.tf`)
   - Stores uploaded ZIP files
   - Versioning enabled for data protection
   - Server-side encryption (AES256)
   - Lifecycle policy: auto-delete after 7 days
   - Public access blocked

2. **IAM Policy** (`ingestion-s3-access`)
   - Grants S3 permissions: PutObject, GetObject, DeleteObject, ListBucket, HeadObject
   - Scoped to the ingestion bucket only

3. **IRSA Role** (`ingestion-service-account-role`)
   - IAM role for Kubernetes service account
   - Uses OIDC provider for EKS
   - Trust policy allows service account to assume role

4. **Kubernetes Service Account** (`k8s/serviceaccount-ingestion.yaml`)
   - Annotated with IAM role ARN
   - Used by temporal-worker pods

## Deployment

### 1. Apply Terraform Changes

```bash
cd terraform
terraform plan
terraform apply
```

### 2. Update Kubernetes Manifests

After Terraform apply, get the outputs:

```bash
# Get S3 bucket name and IAM role ARN
terraform output s3_ingestion_bucket_name
terraform output ingestion_service_account_role_arn
```

### 3. Apply Kubernetes Resources

Use the helper commands from Terraform outputs:

```bash
# Apply service account with IAM role ARN
terraform output -raw kubectl_apply_ingestion_sa_command | bash

# Update ConfigMap with S3 bucket name
terraform output -raw kubectl_update_configmap_command | bash

# Apply updated temporal-worker deployment
kubectl apply -f k8s/temporal-worker.yaml
```

### 4. Restart Pods

```bash
# Restart temporal workers to pick up new environment variables
kubectl rollout restart deployment/temporal-worker

# Verify pods are running
kubectl get pods -l app.kubernetes.io/component=worker
```

## Environment Variables

The following environment variables control S3 storage:

- **`AWS_S3_BUCKET`** (required for S3): S3 bucket name
- **`AWS_S3_PREFIX`** (optional): Key prefix, defaults to `"uploads/"`
- **`AWS_ENDPOINT_URL`** (optional): Custom endpoint for S3-compatible services (MinIO)

If `AWS_S3_BUCKET` is not set, the system falls back to local filesystem storage.

## File Lifecycle

1. **Upload**: User uploads ZIP → Ingestion API saves to S3
2. **Processing**: Worker downloads from S3, extracts, processes files
3. **Cleanup**:
   - Worker deletes from S3 after successful extraction
   - S3 lifecycle policy auto-deletes files older than 7 days (safety net)

## IAM Permissions

The IRSA role has the following S3 permissions:

```json
{
  "Effect": "Allow",
  "Action": [
    "s3:PutObject",
    "s3:GetObject",
    "s3:DeleteObject",
    "s3:ListBucket",
    "s3:HeadObject"
  ],
  "Resource": [
    "arn:aws:s3:::bucket-name",
    "arn:aws:s3:::bucket-name/*"
  ]
}
```

## Monitoring

Check S3 usage:

```bash
# List objects in bucket
aws s3 ls s3://$(terraform output -raw s3_ingestion_bucket_name)/uploads/

# Check bucket size
aws s3 ls s3://$(terraform output -raw s3_ingestion_bucket_name) --recursive --summarize
```

Check IRSA configuration:

```bash
# Verify service account annotation
kubectl get serviceaccount ingestion-service-account -o yaml

# Check pod environment
kubectl exec -it <temporal-worker-pod> -- env | grep AWS
```

## Troubleshooting

### Pods can't access S3

1. **Check IRSA annotation**:
   ```bash
   kubectl describe serviceaccount ingestion-service-account
   ```
   Should show: `eks.amazonaws.com/role-arn: arn:aws:iam::...`

2. **Check pod service account**:
   ```bash
   kubectl get pod <worker-pod> -o jsonpath='{.spec.serviceAccountName}'
   ```
   Should return: `ingestion-service-account`

3. **Check IAM role trust policy**:
   ```bash
   aws iam get-role --role-name <role-name>
   ```

4. **Check pod logs**:
   ```bash
   kubectl logs <worker-pod> | grep -i s3
   ```

### Files not being deleted from S3

- Check worker logs for cleanup errors
- Verify lifecycle policy: `aws s3api get-bucket-lifecycle-configuration --bucket <bucket-name>`
- Manually clean up if needed: `aws s3 rm s3://<bucket-name>/uploads/ --recursive`

## Cost Optimization

- **Lifecycle policy**: Auto-deletes files after 7 days
- **Worker cleanup**: Deletes files immediately after processing
- **Versioning**: Old versions deleted after 1 day
- **Encryption**: No additional cost (SSE-S3)

Expected costs (approximate):
- Storage: $0.023/GB/month
- PUT requests: $0.005/1000 requests
- GET requests: $0.0004/1000 requests

For 1000 uploads/day with 10MB files:
- Storage: ~$0.23/month (assuming 1-day retention)
- Requests: ~$0.15/month
- **Total**: ~$0.40/month

## Rollback

To rollback to local filesystem storage:

1. Remove `AWS_S3_BUCKET` from ConfigMap
2. Restart pods: `kubectl rollout restart deployment/temporal-worker`
3. (Optional) Keep S3 infrastructure for future use or destroy:
   ```bash
   terraform destroy -target=aws_s3_bucket.ingestion_uploads
   ```
