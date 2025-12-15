# RDS PostgreSQL for Temporal
#
# This creates a PostgreSQL database for Temporal workflow engine.
# For staging/demo, we use a small instance in a single AZ.
# For production, use multi-AZ deployment with larger instances.

resource "random_password" "temporal_db_password" {
  length  = 32
  special = true
  # Avoid characters that might cause issues in connection strings
  override_special = "!#$%&*()-_=+[]{}<>:?"
}

resource "aws_db_subnet_group" "temporal" {
  name       = "${var.project_name}-${var.environment}-temporal-db"
  subnet_ids = module.vpc.private_subnets

  tags = {
    Name        = "${var.project_name}-${var.environment}-temporal-db"
    Environment = var.environment
    Project     = var.project_name
    ManagedBy   = "Terraform"
  }
}

resource "aws_security_group" "temporal_rds" {
  name        = "${var.project_name}-${var.environment}-temporal-rds"
  description = "Security group for Temporal RDS PostgreSQL"
  vpc_id      = module.vpc.vpc_id

  # Allow PostgreSQL access from EKS nodes
  ingress {
    description     = "PostgreSQL from EKS nodes"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.eks_nodes.id]
  }

  # No outbound rules needed for RDS
  egress {
    description = "No outbound traffic needed"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name        = "${var.project_name}-${var.environment}-temporal-rds"
    Environment = var.environment
    Project     = var.project_name
    ManagedBy   = "Terraform"
  }
}

resource "aws_db_instance" "temporal" {
  # Basic Configuration
  identifier     = "${var.project_name}-${var.environment}-temporal"
  engine         = "postgres"
  engine_version = "16.11"
  instance_class = var.temporal_db_instance_class

  # Database Configuration
  db_name  = "temporal"
  username = "temporal"
  password = random_password.temporal_db_password.result
  port     = 5432

  # Storage Configuration
  allocated_storage     = var.temporal_db_allocated_storage
  max_allocated_storage = var.temporal_db_max_allocated_storage
  storage_type          = "gp3"
  storage_encrypted     = true

  # High Availability (disabled for staging, enable for production)
  multi_az               = var.temporal_db_multi_az
  db_subnet_group_name   = aws_db_subnet_group.temporal.name
  vpc_security_group_ids = [aws_security_group.temporal_rds.id]

  # Backup Configuration
  backup_retention_period = var.temporal_db_backup_retention_days
  backup_window           = "03:00-04:00"         # UTC
  maintenance_window      = "mon:04:00-mon:05:00" # UTC

  # Performance and Monitoring
  performance_insights_enabled          = true
  performance_insights_retention_period = 7
  enabled_cloudwatch_logs_exports       = ["postgresql", "upgrade"]
  monitoring_interval                   = 60
  monitoring_role_arn                   = aws_iam_role.rds_monitoring.arn

  # Deletion Protection (enable for production)
  deletion_protection       = var.temporal_db_deletion_protection
  skip_final_snapshot       = var.environment != "production"
  final_snapshot_identifier = var.environment == "production" ? "${var.project_name}-${var.environment}-temporal-final-${formatdate("YYYY-MM-DD-hhmm", timestamp())}" : null

  # Auto minor version upgrades
  auto_minor_version_upgrade = true

  # Parameter group (using default for now)
  parameter_group_name = "default.postgres16"

  tags = {
    Name        = "${var.project_name}-${var.environment}-temporal"
    Environment = var.environment
    Project     = var.project_name
    ManagedBy   = "Terraform"
    Purpose     = "Temporal Workflow Engine"
  }

  lifecycle {
    # Prevent accidental deletion in production
    prevent_destroy = false      # Set to true for production
    ignore_changes  = [password] # Password managed separately
  }
}

# IAM Role for RDS Enhanced Monitoring
resource "aws_iam_role" "rds_monitoring" {
  name = "${var.project_name}-${var.environment}-rds-monitoring"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "monitoring.rds.amazonaws.com"
      }
    }]
  })

  tags = {
    Name        = "${var.project_name}-${var.environment}-rds-monitoring"
    Environment = var.environment
    Project     = var.project_name
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "rds_monitoring" {
  role       = aws_iam_role.rds_monitoring.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

# Outputs
output "temporal_db_endpoint" {
  description = "Temporal database endpoint"
  value       = aws_db_instance.temporal.endpoint
  sensitive   = false
}

output "temporal_db_address" {
  description = "Temporal database address (without port)"
  value       = aws_db_instance.temporal.address
  sensitive   = false
}

output "temporal_db_port" {
  description = "Temporal database port"
  value       = aws_db_instance.temporal.port
  sensitive   = false
}

output "temporal_db_name" {
  description = "Temporal database name"
  value       = aws_db_instance.temporal.db_name
  sensitive   = false
}

output "temporal_db_username" {
  description = "Temporal database username"
  value       = aws_db_instance.temporal.username
  sensitive   = true
}

output "temporal_db_password" {
  description = "Temporal database password"
  value       = random_password.temporal_db_password.result
  sensitive   = true
}

output "temporal_db_connection_string" {
  description = "Temporal database connection string (PostgreSQL format)"
  value       = "postgresql://${aws_db_instance.temporal.username}:${urlencode(random_password.temporal_db_password.result)}@${aws_db_instance.temporal.endpoint}/${aws_db_instance.temporal.db_name}"
  sensitive   = true
}

# Kubernetes Secret for Temporal Database Credentials
resource "kubectl_manifest" "temporal_db_secret" {
  yaml_body = yamlencode({
    apiVersion = "v1"
    kind       = "Secret"
    metadata = {
      name      = "temporal-db-secret"
      namespace = "default"
      labels = {
        app       = "temporal"
        component = "database"
      }
    }
    type = "Opaque"
    stringData = {
      host     = aws_db_instance.temporal.address
      port     = tostring(aws_db_instance.temporal.port)
      username = aws_db_instance.temporal.username
      password = random_password.temporal_db_password.result
      database = aws_db_instance.temporal.db_name
    }
  })

  depends_on = [
    aws_eks_cluster.main,
    aws_eks_node_group.main,
    aws_db_instance.temporal
  ]
}
