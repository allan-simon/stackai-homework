# VectorDB AWS Infrastructure - Ireland (eu-west-1)

This directory contains Terraform configuration for deploying VectorDB infrastructure on AWS in the Ireland region using **Terraform Workspaces** for environment management.

## Architecture

The infrastructure uses the **AWS VPC Module** (industry best practice) and includes:
- **VPC**: Isolated network (configurable CIDR per environment)
- **Subnets**: 3 public and 3 private subnets across 3 availability zones (eu-west-1a, eu-west-1b, eu-west-1c)
- **Internet Gateway**: For public subnet internet access
- **NAT Gateway**: For private subnet outbound internet access
  - Single NAT for dev/staging (cost optimization)
  - Multi-AZ NAT for production (high availability)
- **Route Tables**: Separate routing for public and private subnets
- **VPC Flow Logs**: Network traffic logging to CloudWatch
- **Kubernetes Resources**:
  - **AWS Load Balancer Controller**: Deployed via Helm for ALB/NLB management
  - **Temporal Workflow Engine**: Deployed via kubectl provider for durable workflows (demo config with SQLite)

## Module Architecture

We use the official **terraform-aws-modules/vpc/aws** module which:
- ✅ Reduces code from ~200 lines to ~70 lines
- ✅ Follows AWS best practices
- ✅ Battle-tested by thousands of production deployments
- ✅ Maintained by the community
- ✅ Handles edge cases and proper resource dependencies

## Environment Strategy

We use **Terraform Workspaces** with environment-specific variable files:

| Environment | CIDR | NAT Strategy | Flow Log Retention | Cost/Month |
|-------------|------|--------------|-------------------|------------|
| **dev** | 10.0.0.0/16 | Single NAT | 7 days | ~$35 |
| **staging** | 10.1.0.0/16 | Single NAT | 14 days | ~$40 |
| **production** | 10.2.0.0/16 | Multi-AZ NAT (HA) | 30 days | ~$105 |

## Temporal Workflow Engine

⚠️ **DEMO CONFIGURATION - NOT FOR PRODUCTION USE** ⚠️

Terraform deploys Temporal infrastructure using the kubectl provider to apply our custom K8s manifests:

**What gets deployed:**
- Temporal Server (StatefulSet with SQLite backend, 1 replica)
- Temporal Worker (Deployment, 2 replicas)
- Services (headless + ClusterIP for server)

**Demo setup uses:**
- SQLite for Temporal's internal state (single node)
- Persistent volume for data storage
- Suitable for interview/demo scale only

**For production, you should:**
1. Use the official Temporal Helm chart
2. Use PostgreSQL, MySQL, or Cassandra (not SQLite)
3. Deploy multiple replicas with proper clustering
4. Use managed database services (e.g., AWS RDS)

**Access Temporal Web UI:**
```bash
kubectl port-forward svc/temporal-server 8233:8233 -n default
open http://localhost:8233
```

The manifests are sourced from `../k8s/temporal-server.yaml` and `../k8s/temporal-worker.yaml`.

## Prerequisites

1. **AWS CLI** configured with appropriate credentials:
   ```bash
   aws configure
   ```

2. **Terraform** installed (v1.0+):
   ```bash
   terraform version
   ```

3. **AWS Permissions**: Ensure your AWS credentials have permissions to create:
   - VPC, Subnets, Internet Gateways, NAT Gateways
   - Route Tables, Elastic IPs
   - CloudWatch Log Groups
   - IAM Roles and Policies
   - EKS Clusters and Node Groups
   - Kubernetes resources (via kubectl provider)

## Quick Start - Development Environment

### 1. Initialize Terraform

```bash
cd terraform
terraform init
```

This will download the AWS provider and VPC module.

### 2. Create and Select Workspace

```bash
# Create dev workspace (if not exists)
terraform workspace new dev

# Or select existing workspace
terraform workspace select dev

# Verify current workspace
terraform workspace show
```

### 3. Plan Infrastructure

```bash
terraform plan -var-file="dev.tfvars"
```

Review the planned changes carefully.

### 4. Apply Infrastructure

```bash
terraform apply -var-file="dev.tfvars"
```

Type `yes` when prompted to create the infrastructure.

### 5. View Outputs

```bash
terraform output
```

## Multi-Environment Deployment

### Deploy to Staging

```bash
# Create staging workspace
terraform workspace new staging
terraform workspace select staging

# Plan and apply
terraform plan -var-file="staging.tfvars"
terraform apply -var-file="staging.tfvars"
```

### Deploy to Production

```bash
# Create production workspace
terraform workspace new production
terraform workspace select production

# Plan and apply with extra caution
terraform plan -var-file="production.tfvars"
terraform apply -var-file="production.tfvars"
```

### List and Switch Workspaces

```bash
# List all workspaces
terraform workspace list

# Switch to specific workspace
terraform workspace select dev
terraform workspace select staging
terraform workspace select production
```

## Configuration Files

| File | Purpose |
|------|---------|
| `provider.tf` | AWS provider configuration |
| `backend.tf` | S3 backend configuration (commented out initially) |
| `variables.tf` | Input variable definitions |
| `vpc.tf` | **VPC Module configuration** |
| `outputs.tf` | Output definitions |
| `dev.tfvars` | Development environment values |
| `staging.tfvars` | Staging environment values |
| `production.tfvars` | Production environment values |

## Variables

| Variable | Description | Dev | Staging | Production |
|----------|-------------|-----|---------|------------|
| `aws_region` | AWS region | eu-west-1 | eu-west-1 | eu-west-1 |
| `environment` | Environment name | dev | staging | production |
| `vpc_cidr` | VPC CIDR block | 10.0.0.0/16 | 10.1.0.0/16 | 10.2.0.0/16 |
| `single_nat_gateway` | Use single NAT | true | true | false |
| `flow_log_retention_days` | Flow log retention | 7 | 14 | 30 |

## Outputs

After applying, Terraform will output:

**Network Outputs:**
- `vpc_id` - VPC ID
- `vpc_cidr` - VPC CIDR block
- `public_subnet_ids` - List of public subnet IDs
- `private_subnet_ids` - List of private subnet IDs
- `nat_gateway_ids` - NAT Gateway IDs
- `internet_gateway_id` - Internet Gateway ID
- `availability_zones` - Availability zones used
- `public_route_table_ids` - Public route table IDs
- `private_route_table_ids` - Private route table IDs

**EKS Outputs:**
- `eks_cluster_id` - EKS cluster name
- `eks_cluster_endpoint` - EKS API endpoint
- `kubectl_config_command` - Command to configure kubectl
- `ecr_repository_url` - ECR repository URL

**Temporal Outputs:**
- `temporal_server_deployed` - Whether Temporal server is deployed
- `temporal_worker_deployed` - Whether Temporal worker is deployed
- `temporal_access_command` - Command to access Temporal Web UI
- `temporal_server_endpoint` - Temporal gRPC endpoint (internal)

## State Management

### Local State (Current Default)

Each workspace maintains its own state file locally in `terraform.tfstate.d/<workspace>/`

### Remote State (Recommended for Production)

🆕 **2025 Update**: We now use a **bootstrap approach** with Terraform itself creating the S3 bucket!

#### Step 1: Run Bootstrap

The `bootstrap/` folder contains Terraform config to create the S3 backend infrastructure:

```bash
cd bootstrap/
terraform init
terraform apply

# Get the backend configuration
terraform output backend_config
```

This creates:
- ✅ Encrypted S3 bucket with versioning
- ✅ Public access blocked
- ✅ Lifecycle policies (90-day retention)
- ✅ Optional DynamoDB table (disabled by default - S3 has native locking now!)

See [`bootstrap/README.md`](bootstrap/README.md) for detailed instructions.

#### Step 2: Enable Remote Backend

After bootstrap completes:

1. Uncomment the appropriate backend block in `backend.tf`
2. Migrate state:
   ```bash
   cd ../  # Back to main terraform directory
   terraform init -migrate-state
   ```

Workspaces will automatically be managed in S3 with proper isolation.

**Note**: Bootstrap state is stored locally in `bootstrap/terraform.tfstate` and committed to git (it's small and contains no secrets).

## Cost Breakdown

### Development (~$35/month)
- 1 NAT Gateway: ~$32/month
- VPC Flow Logs: ~$3/month
- **Total: ~$35/month**

### Staging (~$40/month)
- 1 NAT Gateway: ~$32/month
- VPC Flow Logs (14 days): ~$8/month
- **Total: ~$40/month**

### Production (~$105/month)
- 3 NAT Gateways (HA): ~$96/month
- VPC Flow Logs (30 days): ~$9/month
- **Total: ~$105/month**

💡 **Cost Optimization Tip**: For non-prod environments, use `single_nat_gateway = true` to save ~$64/month per environment.

## Cleanup

To destroy infrastructure for a specific environment:

```bash
# Select workspace
terraform workspace select dev

# Destroy (use correct tfvars file)
terraform destroy -var-file="dev.tfvars"
```

⚠️ **Warning**: This will delete all resources in that workspace. Make sure you have backups if needed.

## Workspace Best Practices

1. **Always specify the tfvars file** matching your workspace to avoid configuration drift
2. **Verify workspace before applying**: `terraform workspace show`
3. **Use separate CIDR blocks** per environment to enable VPC peering if needed
4. **Never delete the default workspace** - it's required by Terraform
5. **Document workspace-specific notes** in tfvars comments

## Common Commands Reference

```bash
# Initialize (do once)
terraform init

# Workspace management
terraform workspace list
terraform workspace new <name>
terraform workspace select <name>
terraform workspace show

# Plan and apply (always with correct tfvars)
terraform plan -var-file="<env>.tfvars"
terraform apply -var-file="<env>.tfvars"

# Outputs
terraform output
terraform output -json

# Destroy
terraform destroy -var-file="<env>.tfvars"
```

## Next Steps

After the base infrastructure is set up, you can add:
- [x] EKS cluster configuration
- [x] Security groups for application tiers
- [x] AWS Load Balancer Controller IAM role
- [ ] RDS database instances
- [ ] Route53 DNS configuration
- [ ] ElastiCache for Redis (if needed)
- [ ] S3 buckets for application data/backups
- [ ] CloudFront distribution
- [ ] CloudWatch Container Insights
- [ ] VPC Endpoints (cost optimization)

## Troubleshooting

### Error: Workspace already exists

If the workspace already exists, just select it:
```bash
terraform workspace select <name>
```

### Error: VPC already exists

If you see errors about existing resources, check if you're in the right workspace:
```bash
terraform workspace show
```

### NAT Gateway taking long

NAT Gateway creation can take 3-5 minutes. Be patient during `terraform apply`.

### State lock errors

If state is locked, you can force unlock (use with caution):
```bash
terraform force-unlock <lock-id>
```

### Module download fails

If the VPC module fails to download:
```bash
rm -rf .terraform
terraform init -upgrade
```

## Module Documentation

Full VPC module documentation: https://registry.terraform.io/modules/terraform-aws-modules/vpc/aws/latest

## Support

For issues or questions, reach out to the team in the Slack channel.
