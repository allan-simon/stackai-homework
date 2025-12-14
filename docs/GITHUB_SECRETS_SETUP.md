# GitHub Secrets Setup for CD Pipeline

This document explains how to configure GitHub Secrets for the CI/CD pipeline to deploy to AWS EKS.

## Required Secrets

### 1. COHERE_API_KEY

**Purpose**: Text-to-embedding conversion for natural language search

**How to add**:
1. Go to your GitHub repository
2. Navigate to **Settings** → **Secrets and variables** → **Actions**
3. Click **New repository secret**
4. Name: `COHERE_API_KEY`
5. Value: `pa6sRhnVAedMVClPAwoCvC1MjHKEwjtcGSTjWRMd` (from HOMEWORK.md)
6. Click **Add secret**

**Used by**:
- `.github/workflows/cd-staging.yml` - Deploys to staging EKS
- `.github/workflows/cd-production.yml` - Deploys to production EKS

**How it flows**:
```
GitHub Secret (COHERE_API_KEY)
    ↓
GitHub Actions Workflow (cd-staging.yml / cd-production.yml)
    ↓
kubectl create secret (vectordb-secrets)
    ↓
K8s Deployment (deployment.yaml)
    ↓
Environment Variable (COHERE_API_KEY)
    ↓
Application (config.py)
```

### 2. AWS_ACCESS_KEY_ID & AWS_SECRET_ACCESS_KEY

**Purpose**: AWS credentials for EKS deployment

**How to add**: (Same process as above, but with your AWS credentials)

### 3. SLACK_WEBHOOK_URL (Optional)

**Purpose**: Slack notifications for deployment status

## Secret Injection Flow

### Staging Deployment

When you push to `master` branch:

1. GitHub Actions runs `cd-staging.yml`
2. Before deploying, it creates/updates the K8s secret:
   ```bash
   kubectl create secret generic vectordb-secrets \
     --from-literal=cohere-api-key="${{ secrets.COHERE_API_KEY }}" \
     --dry-run=client -o yaml | kubectl apply -f -
   ```
3. The deployment references this secret:
   ```yaml
   env:
   - name: COHERE_API_KEY
     valueFrom:
       secretKeyRef:
         name: vectordb-secrets
         key: cohere-api-key
   ```
4. Application reads from `os.getenv("COHERE_API_KEY")`

### Production Deployment

Same flow as staging, but requires manual approval before deployment.

## Security Notes

- ✅ API keys are stored in GitHub Secrets (encrypted)
- ✅ Secrets are injected at deployment time (never committed to git)
- ✅ K8s secrets are base64 encoded and stored in etcd
- ✅ Application reads from environment variables (12-factor app)
- ⚠️ For production, consider using AWS Secrets Manager or HashiCorp Vault

## Local Development

For local development, you can:

1. **Set environment variable**:
   ```bash
   export COHERE_API_KEY="pa6sRhnVAedMVClPAwoCvC1MjHKEwjtcGSTjWRMd"
   ```

2. **Use .env file** (not committed):
   ```bash
   echo "COHERE_API_KEY=pa6sRhnVAedMVClPAwoCvC1MjHKEwjtcGSTjWRMd" > .env
   ```

3. **Use default value** (already configured):
   The `config.py` has a default value from HOMEWORK.md for convenience.

## Verifying the Secret

After deployment, verify the secret is correctly injected:

```bash
# Connect to EKS cluster
aws eks update-kubeconfig --region eu-west-1 --name <cluster-name>

# Check if secret exists
kubectl get secret vectordb-secrets -n default

# Check if pod has the environment variable (without revealing value)
kubectl exec -it deployment/vectordb -n default -- env | grep COHERE_API_KEY
```

## Troubleshooting

### Secret not found error

If you see: `Error: secret "vectordb-secrets" not found`

**Solution**: The CD pipeline creates this automatically. If deploying manually:
```bash
kubectl create secret generic vectordb-secrets \
  --from-literal=cohere-api-key="YOUR_API_KEY"
```

### API key not working

1. Check GitHub Secret is set correctly
2. Check CD pipeline logs for secret creation
3. Verify pod has environment variable
4. Check application logs for Cohere API errors

## References

- [GitHub Actions Secrets Documentation](https://docs.github.com/en/actions/security-guides/encrypted-secrets)
- [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
- [12-Factor App Config](https://12factor.net/config)
