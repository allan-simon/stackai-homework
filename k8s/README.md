# Kubernetes Manifests for VectorDB

This directory contains basic Kubernetes manifests for deploying the VectorDB application to a Kubernetes cluster.

## Architecture

The deployment consists of:
- **ConfigMap**: Application configuration (environment variables)
- **Deployment**: 3 replicas of the FastAPI application
- **Service**: ClusterIP service exposing the application on port 80

## Prerequisites

1. **Kubernetes cluster** (EKS, GKE, or local with minikube/kind)
2. **kubectl** configured to connect to your cluster
3. **Docker image** built and available (either in ECR, Docker Hub, or locally)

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

```bash
# Apply all manifests
kubectl apply -f k8s/

# Or apply them individually in order
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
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

### Current Setup (Development)

The deployment uses `emptyDir` volumes, which means:
- ✅ Simple setup, no additional resources
- ❌ Data is lost when pod restarts
- ❌ Not suitable for production

### Production Setup (TODO)

For production, you should use PersistentVolumeClaims:

1. Create a PVC manifest (`pvc.yaml`):

```yaml
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: vectordb-data
spec:
  accessModes:
    - ReadWriteOnce
  resources:
    requests:
      storage: 20Gi
  storageClassName: gp3  # Use your cluster's storage class
```

2. Update the deployment to use the PVC:

```yaml
volumes:
- name: data
  persistentVolumeClaim:
    claimName: vectordb-data
```

3. Apply both:

```bash
kubectl apply -f k8s/pvc.yaml
kubectl apply -f k8s/deployment.yaml
```

**Note**: With PVC, only 1 replica can mount the volume (ReadWriteOnce). For multi-replica setup with persistence, you'll need a distributed storage solution or a StatefulSet.

## Scaling

### Manual Scaling

```bash
# Scale to 5 replicas
kubectl scale deployment/vectordb --replicas=5

# Scale down to 1 replica
kubectl scale deployment/vectordb --replicas=1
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

## Cleanup

To remove all resources:

```bash
# Delete all at once
kubectl delete -f k8s/

# Or individually
kubectl delete deployment vectordb
kubectl delete service vectordb
kubectl delete configmap vectordb-config
```

## Next Steps

1. **Add Ingress** - Expose the service externally with an Ingress controller
2. **Add PVC** - Use PersistentVolumeClaims for data persistence
3. **Add HPA** - Implement auto-scaling based on CPU/memory
4. **Create Helm Chart** - Package these manifests as a Helm chart for easier management
5. **Add Secrets** - Move sensitive config to Kubernetes Secrets
6. **Add Network Policies** - Implement network segmentation
7. **Add Service Mesh** - Consider Istio or Linkerd for advanced traffic management

## Related Documentation

- [Terraform EKS Infrastructure](../terraform/README.md)
- [Docker Configuration](../docker/Dockerfile)
- [Application Configuration](../src/vectordb/config.py)
