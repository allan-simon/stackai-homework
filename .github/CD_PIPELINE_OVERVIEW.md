# CD Pipeline Overview

This document provides an overview of the Continuous Deployment (CD) pipeline for VectorDB.

## 🎯 Pipeline Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Code Changes                              │
└────────────┬────────────────────────────────────────────────┘
             │
    ┌────────▼────────┐
    │   CI Pipeline    │  ✅ Lint, Test, Build
    │    (ci.yml)      │
    └────────┬────────┘
             │
    ┌────────▼────────────────────────────────────────────────┐
    │                 Push to master                           │
    └────────┬────────────────────────────────────────────────┘
             │
    ┌────────▼────────┐
    │  CD Staging      │  🚀 Auto-deploy to staging EKS
    │ (cd-staging.yml) │     - Build & push to ECR
    └────────┬────────┘     - Deploy to EKS
             │              - Smoke tests
             │
    ┌────────▼────────────────────────────────────────────────┐
    │              Create Release Tag (v1.0.0)                 │
    └────────┬────────────────────────────────────────────────┘
             │
    ┌────────▼────────┐
    │ CD Production    │  🎖️ Manual approval → Deploy to prod
    │(cd-production.yml│     - Build & push to ECR
    └────────┬────────┘     - Security scan (FAIL on HIGH/CRITICAL)
             │              - Manual approval gate ⏸️
             │              - Deploy to production EKS
             │              - Integration tests
             │              - Auto-rollback on failure
             │
    ┌────────▼────────┐
    │   Production     │  ✅ Live
    │    Running       │
    └─────────────────┘
```

## 📋 Workflow Files

### 1. CI Pipeline (`ci.yml`)
**Trigger:** Every PR and push to master

**Steps:**
1. Lint (black, ruff, mypy)
2. Run tests with coverage
3. Build Docker image (no push)
4. Upload coverage to Codecov

**Duration:** ~3-5 minutes

### 2. CD Staging (`cd-staging.yml`)
**Trigger:** Push to `master` branch

**Steps:**
1. **Build and Push:**
   - Build Docker image
   - Tag: `staging-{SHORT_SHA}` and `staging-latest`
   - Push to ECR (staging)
   - Vulnerability scan (warn only)

2. **Deploy:**
   - Configure kubectl for staging EKS
   - Update deployment image
   - Wait for rollout (5min timeout)
   - Verify all replicas ready

3. **Test:**
   - Health check smoke test
   - Verify endpoint responds

4. **Notify:**
   - Slack notification (success/failure)

**Duration:** ~5-8 minutes

### 3. CD Production (`cd-production.yml`)
**Trigger:** Release tag creation (e.g., `v1.0.0`)

**Steps:**
1. **Build and Push:**
   - Build Docker image from release tag
   - Tag: `{VERSION}`, `production-latest`, `latest`
   - Push to ECR (production)
   - Vulnerability scan (**FAIL on HIGH/CRITICAL**)
   - Generate SBOM (Software Bill of Materials)

2. **Approval Gate:** ⏸️
   - Requires manual approval in GitHub Actions
   - Configured via GitHub Environments

3. **Deploy:**
   - Backup current deployment (for rollback)
   - Configure kubectl for production EKS
   - Update deployment image
   - Wait for rollout (10min timeout)
   - Verify all replicas ready

4. **Test:**
   - Health check
   - API version check
   - Integration tests

5. **Rollback (on failure):**
   - Automatic rollback if deployment fails
   - Restore previous deployment state

6. **Notify:**
   - Slack notification with version info

**Duration:** ~10-15 minutes (+ approval wait time)

### 4. Terraform (`terraform.yml`)
**Triggers:**
- PR with changes to `terraform/` directory
- Push to `master` with terraform changes
- Manual workflow dispatch

**Steps:**

**On PR:**
- Run `terraform plan` for all environments
- Comment plan on PR

**On merge to master:**
- Run `terraform apply` for staging
- Requires approval via GitHub Environments

**Manual dispatch:**
- Choose environment (dev/staging/production)
- Choose action (plan/apply/destroy)

**Duration:** ~3-10 minutes (depending on changes)

## 🔐 Security Features

### Staging
- ✅ Image vulnerability scanning (warn)
- ✅ ECR private repository
- ✅ EKS cluster in private subnets
- ✅ AWS credentials stored in GitHub Secrets

### Production
- ✅ Image vulnerability scanning (**FAIL on HIGH/CRITICAL**)
- ✅ SBOM generation for compliance
- ✅ Manual approval gate before deployment
- ✅ Automatic rollback on failure
- ✅ Deployment backup artifacts
- ✅ Production environment protection in GitHub

## 🚀 Deployment Flow

### Staging Deployment
```bash
# 1. Make changes
git checkout -b feature/new-feature
# ... make changes ...
git commit -m "Add new feature"
git push origin feature/new-feature

# 2. Create PR (CI runs)
# ... review and approve ...

# 3. Merge to master
git checkout master
git merge feature/new-feature
git push origin master

# ✅ CD Staging automatically deploys to staging EKS
```

### Production Deployment
```bash
# 1. Ensure staging is stable

# 2. Create release tag
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin v1.0.0

# 3. Go to GitHub Actions
# 4. Approve production deployment
# ✅ CD Production deploys to production EKS
```

## 📊 Monitoring and Observability

### GitHub Actions UI
- View workflow runs: Repository → Actions
- Check logs for each step
- Download artifacts (SBOM, deployment backups)

### Slack Notifications
Configure `SLACK_WEBHOOK_URL` secret for:
- ✅ Successful deployments
- ❌ Failed deployments
- 🔄 Rollback notifications

### AWS CloudWatch
- EKS cluster logs
- Application logs (if configured)
- Metrics and alarms

### kubectl Commands
```bash
# Check staging deployment
aws eks update-kubeconfig --name vectordb-staging --region eu-west-1
kubectl get pods -n default
kubectl logs -f deployment/vectordb-deployment

# Check production deployment
aws eks update-kubeconfig --name vectordb-production --region eu-west-1
kubectl get pods -n default
kubectl describe deployment vectordb-deployment
```

## 🛠️ Setup Checklist

- [ ] Apply Terraform for staging
- [ ] Apply Terraform for production
- [ ] Add GitHub Secrets for staging
- [ ] Add GitHub Secrets for production
- [ ] Configure GitHub Environments
  - [ ] `staging` environment
  - [ ] `production-approval` environment (with approvers)
  - [ ] `production` environment
- [ ] (Optional) Configure Slack webhook
- [ ] Test CI pipeline with PR
- [ ] Test CD staging with merge to master
- [ ] Test CD production with release tag

See [GITHUB_ACTIONS_SETUP.md](GITHUB_ACTIONS_SETUP.md) for detailed setup instructions.

## 🔧 Troubleshooting

### Deployment fails with "Could not find credentials"
**Solution:** Verify GitHub Secrets are correctly set:
```bash
# In repository Settings → Secrets and variables → Actions
AWS_ACCESS_KEY_ID_STAGING
AWS_SECRET_ACCESS_KEY_STAGING
ECR_REPOSITORY_STAGING
EKS_CLUSTER_NAME_STAGING
```

### Deployment stuck at "Waiting for rollout"
**Solution:** Check pod status:
```bash
kubectl get pods -n default
kubectl describe pod <pod-name>
kubectl logs <pod-name>
```

Common issues:
- Image pull errors (ECR permissions)
- Pod crashes (application errors)
- Resource limits (CPU/memory)

### Production approval not showing
**Solution:** Configure GitHub Environment with required reviewers:
1. Repository Settings → Environments
2. Create `production-approval` environment
3. Add "Required reviewers"
4. Add your GitHub username

### Rollback not working
**Solution:** Check deployment history:
```bash
kubectl rollout history deployment/vectordb-deployment -n default
kubectl rollout undo deployment/vectordb-deployment -n default
```

## 📈 Metrics to Track

### Deployment Frequency
- How often we deploy to staging
- How often we deploy to production

### Lead Time
- Time from commit to staging deployment
- Time from release tag to production deployment

### Success Rate
- % of successful staging deployments
- % of successful production deployments
- % of deployments requiring rollback

### MTTR (Mean Time To Recovery)
- Average time to rollback failed deployment
- Average time to fix and redeploy

## 🎯 Future Improvements

1. **Helm Chart Integration**
   - Package application as Helm chart
   - Easier configuration management
   - Rollback via Helm

2. **Canary Deployments**
   - Deploy to subset of pods first
   - Gradually increase traffic
   - Auto-rollback on errors

3. **Blue-Green Deployments**
   - Maintain two environments
   - Switch traffic atomically
   - Zero-downtime deployments

4. **GitOps with ArgoCD**
   - Declarative deployment definitions
   - Automatic sync from git
   - Visual deployment tracking

5. **Advanced Testing**
   - Load testing before production
   - Chaos engineering tests
   - Database migration validation

6. **Cost Optimization**
   - Use GitHub OIDC instead of access keys
   - Spot instances for non-prod
   - Auto-scaling based on load

## 📚 References

- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [AWS EKS Best Practices](https://aws.github.io/aws-eks-best-practices/)
- [Kubernetes Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/)
- [Terraform AWS Provider](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
