# AWS Load Balancer Controller Setup

This guide explains how to deploy the AWS Load Balancer Controller to your EKS cluster to enable Kubernetes Ingress resources backed by AWS Application Load Balancers (ALB).

## Overview

The AWS Load Balancer Controller creates and manages AWS Load Balancers (ALB/NLB) based on Kubernetes Ingress and Service resources. This infrastructure module creates the necessary IAM role using IRSA (IAM Roles for Service Accounts) that the controller needs to manage AWS resources.

## What's Created by Terraform

Terraform automatically creates:

1. **IAM Policy** - Comprehensive policy with permissions to manage:
   - Application Load Balancers (ALB)
   - Network Load Balancers (NLB)
   - Target Groups
   - Security Groups
   - EC2 instances and networking
   - ACM certificates
   - WAF rules

2. **IAM Role** - Role with IRSA trust relationship for:
   - Service Account: `aws-load-balancer-controller`
   - Namespace: `kube-system`

3. **Outputs** - Role ARN and name for Helm chart configuration

## Prerequisites

Before deploying the controller, ensure:

1. ✅ EKS cluster is running (automatically created by Terraform)
2. ✅ OIDC provider is configured (automatically created with EKS)
3. ✅ Terraform has been applied (IAM role is created automatically)
4. ✅ kubectl is configured to access the cluster

## Step 1: Apply Terraform Configuration

The IAM role is created automatically when you apply Terraform:

```bash
cd terraform

# Select your workspace
terraform workspace select dev

# Apply - ALB controller IAM role is created automatically
terraform apply -var-file="dev.tfvars"
```

Verify the outputs:

```bash
terraform output aws_load_balancer_controller_role_arn
terraform output aws_load_balancer_controller_role_name
```

## Step 2: Install AWS Load Balancer Controller

### Option A: Using Helm (Recommended)

1. **Add the EKS Helm repository:**

```bash
helm repo add eks https://aws.github.io/eks-charts
helm repo update
```

2. **Get the IAM role ARN from Terraform:**

```bash
export ALB_CONTROLLER_ROLE_ARN=$(terraform output -raw aws_load_balancer_controller_role_arn)
export CLUSTER_NAME=$(terraform output -raw eks_cluster_id)
export AWS_REGION=$(terraform output -raw aws_region)
```

3. **Install the controller:**

```bash
helm install aws-load-balancer-controller eks/aws-load-balancer-controller \
  -n kube-system \
  --set clusterName=$CLUSTER_NAME \
  --set serviceAccount.create=true \
  --set serviceAccount.name=aws-load-balancer-controller \
  --set serviceAccount.annotations."eks\.amazonaws\.com/role-arn"=$ALB_CONTROLLER_ROLE_ARN \
  --set region=$AWS_REGION \
  --set vpcId=$(terraform output -raw vpc_id)
```

4. **Verify the deployment:**

```bash
kubectl get deployment -n kube-system aws-load-balancer-controller
kubectl logs -n kube-system deployment/aws-load-balancer-controller
```

### Option B: Using kubectl (Manual)

1. **Download the controller manifest:**

```bash
curl -Lo v2_8_0_full.yaml https://github.com/kubernetes-sigs/aws-load-balancer-controller/releases/download/v2.8.0/v2_8_0_full.yaml
```

2. **Create the service account with IRSA annotation:**

```bash
cat <<EOF | kubectl apply -f -
apiVersion: v1
kind: ServiceAccount
metadata:
  name: aws-load-balancer-controller
  namespace: kube-system
  annotations:
    eks.amazonaws.com/role-arn: $(terraform output -raw aws_load_balancer_controller_role_arn)
EOF
```

3. **Apply the controller manifest:**

```bash
kubectl apply -f v2_8_0_full.yaml
```

4. **Update the deployment with cluster name:**

```bash
kubectl patch deployment aws-load-balancer-controller \
  -n kube-system \
  --type='json' \
  -p="[{
    \"op\": \"replace\",
    \"path\": \"/spec/template/spec/containers/0/args\",
    \"value\": [
      \"--cluster-name=$(terraform output -raw eks_cluster_id)\",
      \"--ingress-class=alb\"
    ]
  }]"
```

## Step 3: Verify Installation

Check that the controller is running:

```bash
kubectl get deployment -n kube-system aws-load-balancer-controller

# Expected output:
# NAME                           READY   UP-TO-DATE   AVAILABLE   AGE
# aws-load-balancer-controller   2/2     2            2           1m
```

Check the logs:

```bash
kubectl logs -n kube-system deployment/aws-load-balancer-controller
```

You should see messages like:
```
controller-runtime.metrics    Serving metrics server
setup    Starting EventSource    source=&{channel}
setup    Starting Controller    controller=ingress
setup    Starting workers    worker count=1
```

## Step 4: Create a Test Ingress

Create a simple Ingress resource to test:

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: vectordb-ingress
  namespace: default
  annotations:
    alb.ingress.kubernetes.io/scheme: internet-facing
    alb.ingress.kubernetes.io/target-type: ip
    alb.ingress.kubernetes.io/healthcheck-path: /health
spec:
  ingressClassName: alb
  rules:
  - http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service:
            name: vectordb
            port:
              number: 80
```

Apply it:

```bash
kubectl apply -f ingress.yaml
```

Watch the ALB creation:

```bash
kubectl get ingress vectordb-ingress -w

# After 2-3 minutes, you should see:
# NAME               CLASS   HOSTS   ADDRESS                                                              PORTS   AGE
# vectordb-ingress   alb     *       k8s-default-vectordb-abc123-1234567890.eu-west-1.elb.amazonaws.com   80      3m
```

Test the endpoint:

```bash
ALB_URL=$(kubectl get ingress vectordb-ingress -o jsonpath='{.status.loadBalancer.ingress[0].hostname}')
curl http://$ALB_URL/health
```

## Configuration Options

### Ingress Annotations

Common annotations for ALB Ingress:

```yaml
metadata:
  annotations:
    # ALB Type
    alb.ingress.kubernetes.io/scheme: internet-facing  # or internal

    # Target Type
    alb.ingress.kubernetes.io/target-type: ip  # or instance

    # Health Check
    alb.ingress.kubernetes.io/healthcheck-path: /health
    alb.ingress.kubernetes.io/healthcheck-interval-seconds: '15'
    alb.ingress.kubernetes.io/healthcheck-timeout-seconds: '5'
    alb.ingress.kubernetes.io/healthy-threshold-count: '2'
    alb.ingress.kubernetes.io/unhealthy-threshold-count: '2'

    # SSL/TLS
    alb.ingress.kubernetes.io/certificate-arn: arn:aws:acm:region:account:certificate/xxx
    alb.ingress.kubernetes.io/listen-ports: '[{"HTTP": 80}, {"HTTPS": 443}]'
    alb.ingress.kubernetes.io/ssl-redirect: '443'

    # Tags
    alb.ingress.kubernetes.io/tags: Environment=dev,Project=vectordb

    # Security Groups
    alb.ingress.kubernetes.io/security-groups: sg-xxxxx,sg-yyyyy

    # Subnets (use public subnets for internet-facing)
    alb.ingress.kubernetes.io/subnets: subnet-xxxxx,subnet-yyyyy
```

### Service Annotations (for NLB)

For Network Load Balancer with Service type LoadBalancer:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: vectordb-nlb
  annotations:
    service.beta.kubernetes.io/aws-load-balancer-type: "nlb"
    service.beta.kubernetes.io/aws-load-balancer-scheme: "internet-facing"
spec:
  type: LoadBalancer
  ports:
  - port: 80
    targetPort: 8000
  selector:
    app: vectordb
```

## Troubleshooting

### Controller not creating ALB

1. **Check controller logs:**
   ```bash
   kubectl logs -n kube-system deployment/aws-load-balancer-controller
   ```

2. **Verify IAM role permissions:**
   ```bash
   # The pod should have AWS credentials via IRSA
   kubectl exec -n kube-system deployment/aws-load-balancer-controller -- env | grep AWS
   ```

3. **Check service account annotation:**
   ```bash
   kubectl get sa aws-load-balancer-controller -n kube-system -o yaml

   # Should show:
   # annotations:
   #   eks.amazonaws.com/role-arn: arn:aws:iam::ACCOUNT:role/vectordb-dev-aws-load-balancer-controller
   ```

### ALB created but not accessible

1. **Check security groups:**
   ```bash
   # ALB security group should allow traffic on port 80/443
   aws elbv2 describe-load-balancers --names k8s-default-vectordb-xxx
   aws ec2 describe-security-groups --group-ids sg-xxxxx
   ```

2. **Check target health:**
   ```bash
   aws elbv2 describe-target-health --target-group-arn arn:aws:elasticloadbalancing:...
   ```

3. **Verify pod endpoints:**
   ```bash
   kubectl get endpoints vectordb
   ```

### Permission errors

If you see permission errors in logs:

1. **Verify IAM policy is attached:**
   ```bash
   aws iam get-role --role-name vectordb-dev-aws-load-balancer-controller
   aws iam list-attached-role-policies --role-name vectordb-dev-aws-load-balancer-controller
   ```

2. **Check OIDC provider trust:**
   ```bash
   aws iam get-role --role-name vectordb-dev-aws-load-balancer-controller --query 'Role.AssumeRolePolicyDocument'
   ```

## Cost Considerations

**ALB Pricing (EU-West-1):**
- ALB: ~$0.0225/hour (~$16/month)
- Load Balancer Capacity Units (LCU): $0.008/hour (~$6/month per LCU)
- Data processed: $0.008/GB

**Typical cost for dev environment:**
- 1 ALB with light traffic: ~$20-30/month
- Multiple ALBs (one per Ingress): ~$20-30/month each

**Cost optimization tips:**
- Use `alb.ingress.kubernetes.io/group.name` to share ALB across multiple Ingresses
- Use internal ALBs when possible (same cost, but better security)
- Delete unused Ingress resources promptly

## Next Steps

After setting up the ALB controller:

1. **Update K8s service** - Change from ClusterIP to use Ingress:
   ```bash
   kubectl apply -f k8s/ingress.yaml
   ```

2. **Add HTTPS** - Configure ACM certificate for SSL/TLS

3. **Setup DNS** - Point Route53 domain to ALB

4. **Add monitoring** - CloudWatch metrics for ALB

5. **Configure WAF** - Add AWS WAF for security

## References

- [AWS Load Balancer Controller Documentation](https://kubernetes-sigs.github.io/aws-load-balancer-controller/)
- [Ingress Annotations](https://kubernetes-sigs.github.io/aws-load-balancer-controller/v2.8/guide/ingress/annotations/)
- [IRSA (IAM Roles for Service Accounts)](https://docs.aws.amazon.com/eks/latest/userguide/iam-roles-for-service-accounts.html)
- [ALB Pricing](https://aws.amazon.com/elasticloadbalancing/pricing/)

## Support

For issues with:
- **Infrastructure (IAM roles):** Check Terraform configuration and apply again
- **Controller installation:** Check Helm chart values and Kubernetes resources
- **ALB creation:** Check controller logs and IAM permissions
- **Connectivity:** Check security groups, target health, and pod endpoints
