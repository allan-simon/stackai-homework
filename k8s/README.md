# Kubernetes Manifests for VectorDB

This directory contains basic Kubernetes manifests for deploying the VectorDB application to a Kubernetes cluster.

## Architecture

This directory provides two deployment options:

### Option 1: Standalone Deployment
- **ConfigMap**: Application configuration (environment variables)
- **StorageClass**: EBS storage classes (gp3 and io2)
- **PersistentVolumeClaim**: 20Gi persistent storage for SQLite
- **Deployment**: 1 replica with persistent storage
- **Service**: ClusterIP service exposing the application on port 80

### Option 2: Distributed Raft Cluster
- **ConfigMap**: Application configuration
- **StorageClass**: EBS storage classes
- **StatefulSet**: 3-node Raft cluster with automatic PVCs
- **Services**: Headless service for StatefulSet DNS + load-balanced service

### Temporal Workflow Engine (for RAG workflows)

⚠️ **DEMO CONFIGURATION - NOT FOR PRODUCTION USE** ⚠️

The deployment includes Temporal for durable workflow execution (RAG pipelines). This setup uses **SQLite for simplicity** in demo/interview contexts.

**For production environments, you should:**
1. Use the official [Temporal Helm chart](https://github.com/temporalio/helm-charts)
2. Use PostgreSQL, MySQL, or Cassandra as the backend (NOT SQLite)
3. Deploy multiple replicas with proper clustering
4. Use external managed database services (e.g., AWS RDS)
5. Configure proper monitoring and alerting

**Components:**
- **temporal-server.yaml**: StatefulSet running Temporal server with SQLite backend (1 replica)
- **temporal-worker.yaml**: Deployment running workflow workers (2 replicas)
- **ConfigMap**: Contains `TEMPORAL_HOST` for gRPC connection

**Architecture:**
```
┌─────────────────┐
│  VectorDB API   │──┐
│ (starts         │  │
│  workflows)     │  │
└─────────────────┘  │
                     │ gRPC (port 7233)
┌─────────────────┐  │
│ Temporal Worker │──┤
│ (2 replicas)    │  │
│ (executes RAG   │  │
│  activities)    │  │
└─────────────────┘  │
         │           │
         │           ▼
         │    ┌──────────────────┐
         │    │ Temporal Server  │
         │    │ (StatefulSet)    │
         │    │ + SQLite PVC     │
         │    └──────────────────┘
         │
         ▼
┌─────────────────┐
│ VectorDB SQLite │
│ (shared PVC)    │
└─────────────────┘
```

**Why SQLite is OK for demo:**
- Shows StatefulSet usage with persistent storage
- Demonstrates Temporal integration concepts
- Suitable for interview/demo scale (low throughput)
- Keeps infrastructure simple and understandable

**SQLite limitations:**
- ❌ Single node only (no horizontal scaling)
- ❌ Not suitable for high throughput production workloads
- ❌ Limited concurrent connection handling
- ❌ No built-in replication or high availability

## Prerequisites

1. **Kubernetes cluster** (EKS, GKE, or local with minikube/kind)
2. **kubectl** configured to connect to your cluster
3. **Docker image** built and available (either in ECR, Docker Hub, or locally)

## ⚠️ Important: Bootstrap Before CD Pipeline

**This is a one-time bootstrap required for each environment (staging, production).**

The GitHub Actions CD pipelines (`.github/workflows/cd-staging.yml` and `.github/workflows/cd-production.yml`) **only update existing deployments** with new images using `kubectl set image`. They do **not** create the initial Kubernetes resources.

### What happens if you skip this?

You'll get errors like:
```
Error from server (NotFound): deployments.apps "vectordb" not found
```

### Bootstrap Process

**Before the CD pipeline can work**, you must manually deploy the initial resources **once per environment**:

```bash
# Configure kubectl for your environment
aws eks update-kubeconfig --region eu-west-1 --name <cluster-name>

# Update deployment.yaml with the correct ECR image
# For staging: <account-id>.dkr.ecr.eu-west-1.amazonaws.com/vectordb-staging:staging-latest
# For production: <account-id>.dkr.ecr.eu-west-1.amazonaws.com/vectordb-production:production-latest

# Deploy resources in order (without Temporal)
kubectl apply -f k8s/storageclass.yaml
kubectl apply -f k8s/pvc.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml

# Or with Temporal (for RAG workflows)
kubectl apply -f k8s/storageclass.yaml
kubectl apply -f k8s/pvc.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/temporal-server.yaml
kubectl wait --for=condition=ready pod -l app=temporal,component=server --timeout=120s
kubectl apply -f k8s/temporal-worker.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml

# Verify
kubectl get all -l app=vectordb
kubectl get all -l app=temporal  # if deployed with Temporal
```

**After this bootstrap**, the CD pipeline will automatically update the deployment when changes are pushed to master/main.

## Quick Start

### 1. Build and Push Docker Image (if using remote registry)

```bash
# Build the image
docker build -t vectordb:latest -f docker/Dockerfile .

# Tag for your registry (example with ECR)
docker tag vectordb:latest <account-id>.dkr.ecr.eu-west-1.amazonaws.com/vectordb:latest

# Push to registry
docker push <account-id>.dkr.ecr.eu-west-1.amazonaws.com/vectordb:latest
```

### 2. Update Image in Deployment

Edit `deployment.yaml` and update the image field:

```yaml
spec:
  template:
    spec:
      containers:
      - name: vectordb
        image: <account-id>.dkr.ecr.eu-west-1.amazonaws.com/vectordb:latest
```

### 3. Deploy to Kubernetes

**Option A: Standalone Deployment** (1 replica with persistent storage)

```bash
# Apply in order
kubectl apply -f k8s/storageclass.yaml
kubectl apply -f k8s/pvc.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
```

**Option B: Distributed Raft Cluster** (3 replicas with HA)

```bash
# Apply storage and config first
kubectl apply -f k8s/storageclass.yaml
kubectl apply -f k8s/configmap.yaml

# Deploy StatefulSet (includes services and automatic PVCs)
kubectl apply -f k8s/statefulset.yaml
```

**Option C: With Temporal Workflow Engine** (for RAG workflows)

```bash
# Apply base resources
kubectl apply -f k8s/storageclass.yaml
kubectl apply -f k8s/pvc.yaml
kubectl apply -f k8s/configmap.yaml  # Includes TEMPORAL_HOST config

# Deploy Temporal server (StatefulSet with SQLite)
kubectl apply -f k8s/temporal-server.yaml

# Wait for Temporal server to be ready
kubectl wait --for=condition=ready pod -l app=temporal,component=server --timeout=120s

# Deploy Temporal worker (executes workflow activities)
kubectl apply -f k8s/temporal-worker.yaml

# Deploy main VectorDB API
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml

# Verify all components
kubectl get all -l app=vectordb
kubectl get all -l app=temporal
```

### 4. Verify Deployment

```bash
# Check pods are running
kubectl get pods -l app=vectordb

# Check service
kubectl get svc vectordb

# View logs
kubectl logs -l app=vectordb --tail=100

# Check pod details
kubectl describe pod -l app=vectordb
```

### 5. Test the Application

```bash
# Port forward to access locally
kubectl port-forward svc/vectordb 8080:80

# Test health endpoint
curl http://localhost:8080/health

# Or exec into a pod
kubectl exec -it <pod-name> -- curl http://localhost:8000/health
```

### 6. Access Temporal Web UI (if deployed)

```bash
# Port forward Temporal Web UI
kubectl port-forward svc/temporal-server 8233:8233

# Open in browser
open http://localhost:8233

# Or access directly
curl http://localhost:8233
```

The Temporal Web UI lets you:
- Monitor running workflows
- View workflow history
- Inspect activity execution
- Debug workflow failures

## Configuration

Configuration is managed through the ConfigMap (`configmap.yaml`). Available settings:

| Variable | Default | Description |
|----------|---------|-------------|
| `ENVIRONMENT` | production | Environment name |
| `DEBUG` | false | Enable debug mode |
| `API_HOST` | 0.0.0.0 | API host binding |
| `API_PORT` | 8000 | API port |
| `CORS_ORIGINS` | * | Allowed CORS origins (comma-separated) |
| `DATABASE_PATH` | /app/data/vectordb.sqlite | SQLite database path |
| `DATABASE_WAL_MODE` | true | Enable SQLite WAL mode |
| `LOG_LEVEL` | INFO | Logging level (DEBUG, INFO, WARNING, ERROR) |
| `TEMPORAL_HOST` | temporal-server:7233 | Temporal server gRPC endpoint |

To modify configuration:
1. Edit `k8s/configmap.yaml`
2. Apply changes: `kubectl apply -f k8s/configmap.yaml`
3. Restart pods: `kubectl rollout restart deployment/vectordb`

## Resource Configuration

The deployment specifies resource requests and limits:

**Requests** (guaranteed):
- CPU: 250m (0.25 cores)
- Memory: 512Mi

**Limits** (maximum):
- CPU: 1000m (1 core)
- Memory: 1Gi

Adjust these in `deployment.yaml` based on your workload.

## Health Checks

The deployment includes:

**Liveness Probe**:
- Path: `/health`
- Initial delay: 10s
- Period: 30s
- Timeout: 5s
- Failure threshold: 3

**Readiness Probe**:
- Path: `/health`
- Initial delay: 5s
- Period: 10s
- Timeout: 3s
- Failure threshold: 3

## Data Persistence

### ✅ Production-Ready Persistent Storage

The deployment now includes full persistent storage support:

**Standalone Deployment**:
- Uses PersistentVolumeClaim (`vectordb-data`) with 20Gi storage
- EBS gp3 volumes for cost-effective performance
- `Retain` reclaim policy prevents accidental data loss
- Single replica (ReadWriteOnce access mode)

**StatefulSet (Raft Cluster)**:
- Each pod gets dedicated PVC automatically
- 20Gi for database + 10Gi for Raft logs per pod
- Volume claim templates handle PVC creation
- Supports scaling to 5+ nodes (odd numbers for Raft quorum)

### Storage Classes

Two storage classes are provided:

1. **vectordb-ebs-gp3** (Default)
   - Cost-effective general-purpose SSD
   - 3,000 IOPS, 125 MB/s throughput
   - Suitable for most workloads

2. **vectordb-ebs-io2** (High Performance)
   - Provisioned IOPS SSD
   - 10,000 IOPS for demanding workloads
   - Use for production environments requiring high I/O

### Volume Expansion

Volumes can be expanded without downtime:

```bash
# Edit PVC to increase size
kubectl edit pvc vectordb-data

# Change storage: 20Gi to storage: 50Gi
# Kubernetes will automatically resize the volume
```

### Viewing Persistent Storage

```bash
# List PVCs
kubectl get pvc

# List PVs
kubectl get pv

# Check EBS volumes in AWS
aws ec2 describe-volumes --filters "Name=tag:kubernetes.io/created-for/pvc/name,Values=vectordb-data"
```

## Scaling

### Standalone Deployment

⚠️ Cannot scale beyond 1 replica (uses ReadWriteOnce volume):

```bash
# This will cause issues - multiple pods can't mount the same RWO volume
kubectl scale deployment/vectordb --replicas=3  # DON'T DO THIS
```

### StatefulSet Raft Cluster

✅ Scale to odd numbers (3, 5, 7) for Raft quorum:

```bash
# Scale to 5 nodes
kubectl scale statefulset vectordb-raft --replicas=5

# Each new pod automatically gets its own PVC
kubectl get pvc -l app=vectordb
```

### Auto-scaling (TODO)

For production, consider adding a HorizontalPodAutoscaler:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: vectordb
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: vectordb
  minReplicas: 3
  maxReplicas: 10
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
```

## Troubleshooting

### Pods not starting

```bash
# Check pod status
kubectl get pods -l app=vectordb

# View events
kubectl get events --sort-by='.lastTimestamp'

# Check pod logs
kubectl logs -l app=vectordb --tail=100

# Describe pod for details
kubectl describe pod <pod-name>
```

### Image pull errors

If you see `ImagePullBackOff`:
1. Verify image exists in registry
2. Check image name/tag in deployment
3. Ensure cluster has access to registry (IAM roles for ECR)

### Health check failures

If pods are not becoming ready:
1. Check logs: `kubectl logs <pod-name>`
2. Verify `/health` endpoint works: `kubectl exec <pod-name> -- curl http://localhost:8000/health`
3. Adjust probe timings if app is slow to start

### Service not reachable

```bash
# Check service endpoints
kubectl get endpoints vectordb

# Verify pod labels match service selector
kubectl get pods -l app=vectordb,component=api --show-labels

# Test from another pod
kubectl run -it --rm debug --image=busybox --restart=Never -- wget -O- http://vectordb/health
```

### AWS Load Balancer Controller Webhook Timeout

If you see this error during CD deployments:

```
Error from server (InternalError): error when creating "k8s/service.yaml":
Internal error occurred: failed calling webhook "mservice.elbv2.k8s.aws":
failed to call webhook: Post "https://aws-load-balancer-webhook-service.kube-system.svc:443/mutate-v1-service?timeout=10s":
context deadline exceeded
```

**Root Cause**: The AWS Load Balancer Controller webhook intercepts all Service CREATE operations and had `failurePolicy: Fail`, causing deployments to fail when the webhook timed out.

**Fix Applied**:
1. Updated `terraform/helm.tf` to set `webhookConfig.failurePolicy: Ignore`
2. Added annotation to `service.yaml`: `service.beta.kubernetes.io/aws-load-balancer-type: "none"`

**To apply**: Run `terraform apply` after pulling the latest changes.

**Verification**:
```bash
kubectl get mutatingwebhookconfiguration aws-load-balancer-webhook \
  -o jsonpath='{.webhooks[?(@.name=="mservice.elbv2.k8s.aws")].failurePolicy}'
# Should output: Ignore
```

## Cleanup

To remove all resources:

```bash
# Delete all at once
kubectl delete -f k8s/

# Or individually (without Temporal)
kubectl delete deployment vectordb
kubectl delete service vectordb
kubectl delete configmap vectordb-config
kubectl delete pvc vectordb-data

# With Temporal
kubectl delete deployment temporal-worker
kubectl delete statefulset temporal-server
kubectl delete service temporal-server temporal-server-headless
kubectl delete pvc -l app=temporal
```

Note: PVCs are not automatically deleted when you delete StatefulSets. Delete them manually to free up storage.

## Next Steps

1. **Add Ingress** - Expose the service externally with AWS ALB Ingress controller
2. ✅ **PVC Support** - ~~Use PersistentVolumeClaims for data persistence~~ (DONE)
3. **Add HPA** - Implement auto-scaling for read replicas
4. **Create Helm Chart** - Package these manifests as a Helm chart for easier management
5. **Add Secrets** - Move sensitive config to Kubernetes Secrets
6. **Add Network Policies** - Implement network segmentation
7. **Add Monitoring** - Deploy Prometheus + Grafana for metrics
8. **Add Backup CronJob** - Automated EBS snapshots for disaster recovery

## Related Documentation

- [Terraform EKS Infrastructure](../terraform/README.md)
- [Docker Configuration](../docker/Dockerfile)
- [Application Configuration](../src/vectordb/config.py)
