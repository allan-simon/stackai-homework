# Temporal Setup Guide

This document explains how to set up and manage the Temporal workflow engine in the Kubernetes cluster.

## Architecture

Our Temporal setup uses:
- ✅ **PostgreSQL RDS** for both default and visibility stores (production-ready)
- ✅ **Helm** for managing Temporal server infrastructure (frontend, history, matching, web UI)
- ✅ **Custom worker** deployed via `k8s/temporal-worker.yaml` (runs our vectordb workflow code)
- ❌ **NOT using Elasticsearch** (disabled in Helm values)
- ❌ **NOT using Cassandra** (disabled in Helm values)

## Initial Deployment

### Prerequisites
1. PostgreSQL RDS database is provisioned (e.g., `vectordb-staging-temporal.cl0seikcwelq.eu-west-1.rds.amazonaws.com`)
2. Database secrets created in Kubernetes:
   ```bash
   kubectl create secret generic temporal-default-store \
     --from-literal=password='YOUR_PASSWORD' \
     -n default

   kubectl create secret generic temporal-visibility-store \
     --from-literal=password='YOUR_PASSWORD' \
     -n default
   ```

### Install Temporal via Helm

```bash
# Add Temporal Helm repository
helm repo add temporalio https://go.temporal.io/helm-charts
helm repo update

# Install Temporal (staging)
helm install temporal temporalio/temporal \
  --namespace default \
  --values k8s/temporal-values.yaml

# Wait for Temporal to be ready
kubectl wait --for=condition=ready pod -l app.kubernetes.io/component=frontend --timeout=5m
```

### Create the Default Namespace

After Temporal is deployed, create the "default" namespace for workflows:

```bash
# Get the admintools pod name
ADMIN_POD=$(kubectl get pods -n default -l app.kubernetes.io/component=admintools -o jsonpath='{.items[0].metadata.name}')

# Create the default namespace
kubectl exec -n default $ADMIN_POD -- tctl namespace register default --retention 7
```

### Deploy Custom Worker

Our custom worker (which runs vectordb workflow code) is deployed separately:

```bash
kubectl apply -f k8s/temporal-worker.yaml
```

## Upgrading Temporal

To upgrade the Temporal server:

```bash
# Update Helm repository
helm repo update

# Upgrade Temporal
helm upgrade temporal temporalio/temporal \
  --namespace default \
  --values k8s/temporal-values.yaml
```

**Note:** The CD workflow automatically manages the custom worker deployment.

## Accessing Temporal Web UI

The Temporal Web UI is available internally. To access it:

```bash
# Port forward to local machine
kubectl port-forward svc/temporal-web 8233:8233 -n default

# Open in browser
open http://localhost:8233
```

## Troubleshooting

### Check Temporal Services

```bash
# Check all Temporal components
kubectl get pods -n default -l app.kubernetes.io/instance=temporal

# Check frontend logs
kubectl logs -n default -l app.kubernetes.io/component=frontend

# Check worker logs
kubectl logs -n default -l app.kubernetes.io/component=worker
```

### List Namespaces

```bash
ADMIN_POD=$(kubectl get pods -n default -l app.kubernetes.io/component=admintools -o jsonpath='{.items[0].metadata.name}')
kubectl exec -n default $ADMIN_POD -- tctl namespace list
```

### Common Issues

**Issue: Workers can't connect - "Namespace default not found"**
- Solution: Create the default namespace (see above)

**Issue: Pods pending due to insufficient resources**
- Solution: Check if Elasticsearch is running (should be disabled in helm values)
- Temporary fix: `kubectl scale statefulset elasticsearch-master -n default --replicas=0`

**Issue: Selector immutability error during deployment**
- Solution: The CD workflow automatically handles this by detecting Helm-managed workers and replacing them with our custom worker

## Migration from Existing Helm Installation

If you have an existing Temporal Helm installation that includes Elasticsearch:

1. Scale down Elasticsearch (not needed):
   ```bash
   kubectl scale statefulset elasticsearch-master -n default --replicas=0
   ```

2. Ensure the default namespace exists:
   ```bash
   ADMIN_POD=$(kubectl get pods -n default -l app.kubernetes.io/component=admintools -o jsonpath='{.items[0].metadata.name}')
   kubectl exec -n default $ADMIN_POD -- tctl namespace register default --retention 7 || echo "Namespace already exists"
   ```

3. The CD workflow will handle replacing the Helm generic worker with our custom worker automatically.

## Production Considerations

For production deployments:

1. **Database**: Always use PostgreSQL, MySQL, or Cassandra (never SQLite)
2. **Replicas**: Increase server replica counts for high availability
3. **Monitoring**: Enable Prometheus and Grafana in Helm values
4. **Backups**: Set up automated PostgreSQL backups
5. **Resources**: Ensure adequate CPU/memory for Temporal services
6. **TLS**: Configure proper TLS certificates for production

## References

- [Temporal Helm Chart Documentation](https://github.com/temporalio/helm-charts)
- [Temporal Documentation](https://docs.temporal.io/)
- [Temporal PostgreSQL Setup](https://docs.temporal.io/self-hosted-guide/setup#postgresql)
