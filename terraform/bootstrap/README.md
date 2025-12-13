# Terraform State Bootstrap

This directory contains the bootstrap configuration to create the S3 bucket for storing Terraform state with native locking.

## Why Bootstrap?

The main Terraform configuration needs an S3 bucket to store its state remotely. But we can't create that bucket WITH Terraform if Terraform needs it to exist first! This is the classic "chicken and egg" problem.

**Solution:** This bootstrap folder creates the S3 bucket using Terraform with **local state** (stored in git), then the main Terraform can use that bucket for remote state.

## What This Creates

**S3 Bucket** (`vectordb-terraform-state`):
- Encrypted at rest (AES256)
- Versioning enabled
- Public access blocked
- Native state locking (no DynamoDB needed!)
- Lifecycle rules for old versions (90 days retention)
- Lifecycle rules for incomplete uploads (7 days)

## Usage

### 1. Run Bootstrap (One-Time Setup)

```bash
cd terraform/bootstrap

# Initialize Terraform
terraform init

# Review what will be created
terraform plan

# Create the S3 bucket
terraform apply
```

**Important:** The state for this bootstrap config will be stored in `terraform.tfstate` which should be **committed to git**. This is intentional and safe because:
- It only contains bucket names (no secrets)
- We need this state to destroy resources later if needed
- It's a one-time bootstrap, not frequently changing

### 2. Get Backend Configuration

After applying, get the backend config to use in main Terraform:

```bash
terraform output backend_config
```

Copy this output and update `../backend.tf` in the main Terraform directory.

### 3. Enable Backend in Main Terraform

```bash
cd ../  # Back to main terraform directory

# Uncomment the backend block in backend.tf
# Then run:
terraform init -migrate-state
```

Terraform will ask to migrate your state from local to S3. Type `yes`.

## Cost

- **S3 Bucket**: ~$0.023/GB/month + requests (~$1-2/month total)
- **State Locking**: Free (using S3 native locking)

## Cleanup (Advanced)

⚠️ **Warning:** Only do this if you're sure you want to delete ALL Terraform state!

```bash
# First, destroy main infrastructure
cd ../
terraform destroy -var-file="dev.tfvars"

# Then destroy bootstrap
cd bootstrap/
terraform destroy
```

## Files in This Directory

| File | Purpose |
|------|---------|
| `main.tf` | S3 bucket resources |
| `variables.tf` | Configuration variables |
| `outputs.tf` | Outputs for backend config |
| `terraform.tfvars` | Variable values |
| `terraform.tfstate` | **Local state (committed to git)** |
| `README.md` | This file |

## Best Practices

1. **Run bootstrap once per AWS account** - All environments (dev/staging/prod) use the same state bucket with workspace isolation
2. **Commit the local tfstate** - It's safe and necessary for this bootstrap config
3. **Enable lifecycle prevent_destroy** - Already configured to prevent accidental deletion
4. **Use unique bucket names** - S3 bucket names are globally unique, add a suffix if needed

## Troubleshooting

### Bucket name already taken

S3 bucket names are globally unique. If you get an error, update `state_bucket_name` in `terraform.tfvars`:

```hcl
state_bucket_name = "vectordb-terraform-state-yourcompany"
```

### Can't delete bucket (versioning)

The bucket has `prevent_destroy` lifecycle rule. To delete:

1. First remove the lifecycle rule in `main.tf`
2. Run `terraform apply`
3. Then run `terraform destroy`
