# EKS Cluster Configuration
# Using AWS EKS Module for best practices
# https://registry.terraform.io/modules/terraform-aws-modules/eks/aws/latest

resource "aws_eks_cluster" "main" {
  count = var.enable_eks ? 1 : 0

  name     = "${var.project_name}-${var.environment}"
  role_arn = aws_iam_role.eks_cluster.arn
  version  = var.eks_cluster_version

  vpc_config {
    subnet_ids              = module.vpc.private_subnets
    endpoint_private_access = true
    endpoint_public_access  = var.eks_public_access_enabled
    public_access_cidrs     = var.eks_public_access_cidrs
    security_group_ids      = [aws_security_group.eks_cluster[0].id]
  }

  enabled_cluster_log_types = var.eks_cluster_log_types

  # Encryption configuration (optional)
  dynamic "encryption_config" {
    for_each = var.eks_kms_key_arn != "" ? [1] : []
    content {
      provider {
        key_arn = var.eks_kms_key_arn
      }
      resources = ["secrets"]
    }
  }

  tags = {
    Name        = "${var.project_name}-${var.environment}-eks"
    Environment = var.environment
    Project     = var.project_name
  }

  depends_on = [
    aws_iam_role_policy_attachment.eks_cluster_policy,
    aws_iam_role_policy_attachment.eks_vpc_resource_controller,
  ]
}

# EKS Cluster Addons
resource "aws_eks_addon" "vpc_cni" {
  count = var.enable_eks ? 1 : 0

  cluster_name  = aws_eks_cluster.main[0].name
  addon_name    = "vpc-cni"
  addon_version = var.eks_addon_versions["vpc-cni"]

  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "PRESERVE"

  tags = {
    Name        = "${var.project_name}-${var.environment}-vpc-cni"
    Environment = var.environment
    Project     = var.project_name
  }
}

resource "aws_eks_addon" "coredns" {
  count = var.enable_eks ? 1 : 0

  cluster_name  = aws_eks_cluster.main[0].name
  addon_name    = "coredns"
  addon_version = var.eks_addon_versions["coredns"]

  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "PRESERVE"

  tags = {
    Name        = "${var.project_name}-${var.environment}-coredns"
    Environment = var.environment
    Project     = var.project_name
  }

  # IMPORTANT: CoreDNS runs as a Deployment and requires nodes to schedule pods.
  # Without this dependency, Terraform may try to install the addon before nodes
  # are ready, causing a 20+ minute timeout. This ensures nodes exist first.
  depends_on = [
    aws_eks_node_group.main
  ]
}

resource "aws_eks_addon" "kube_proxy" {
  count = var.enable_eks ? 1 : 0

  cluster_name  = aws_eks_cluster.main[0].name
  addon_name    = "kube-proxy"
  addon_version = var.eks_addon_versions["kube-proxy"]

  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "PRESERVE"

  tags = {
    Name        = "${var.project_name}-${var.environment}-kube-proxy"
    Environment = var.environment
    Project     = var.project_name
  }
}

resource "aws_eks_addon" "ebs_csi_driver" {
  count = var.enable_eks && var.enable_ebs_csi_driver ? 1 : 0

  cluster_name  = aws_eks_cluster.main[0].name
  addon_name    = "aws-ebs-csi-driver"
  addon_version = var.eks_addon_versions["aws-ebs-csi-driver"]

  resolve_conflicts_on_create = "OVERWRITE"
  resolve_conflicts_on_update = "PRESERVE"

  tags = {
    Name        = "${var.project_name}-${var.environment}-ebs-csi-driver"
    Environment = var.environment
    Project     = var.project_name
  }

  # CRITICAL: EBS CSI driver runs as a DaemonSet on worker nodes and requires
  # nodes to be ready before installation. This dependency fixes a race condition
  # where Terraform would attempt to install the driver before nodes exist,
  # resulting in a 20+ minute timeout. With this fix, installation completes
  # in ~45 seconds. See: https://github.com/terraform-aws-modules/terraform-aws-eks/issues/1801
  depends_on = [
    aws_eks_node_group.main
  ]
}

# EKS Node Groups
resource "aws_eks_node_group" "main" {
  for_each = var.enable_eks ? var.eks_node_groups : {}

  cluster_name    = aws_eks_cluster.main[0].name
  node_group_name = "${var.project_name}-${var.environment}-${each.key}"
  node_role_arn   = aws_iam_role.eks_node_group.arn
  subnet_ids      = module.vpc.private_subnets

  # Instance configuration
  instance_types = each.value.instance_types
  capacity_type  = each.value.capacity_type
  # NOTE: disk_size is specified in launch_template, not here. Specifying it in
  # both places causes "Disk size must be specified within the launch template" error.

  # Scaling configuration
  scaling_config {
    desired_size = each.value.desired_size
    min_size     = each.value.min_size
    max_size     = each.value.max_size
  }

  # Update configuration
  update_config {
    max_unavailable_percentage = 33
  }

  # Launch template
  launch_template {
    id      = aws_launch_template.eks_nodes[each.key].id
    version = "$Latest"
  }

  labels = merge(
    {
      Environment = var.environment
      Project     = var.project_name
    },
    each.value.labels
  )

  tags = merge(
    {
      Name        = "${var.project_name}-${var.environment}-${each.key}"
      Environment = var.environment
      Project     = var.project_name
    },
    each.value.tags
  )

  depends_on = [
    aws_iam_role_policy_attachment.eks_worker_node_policy,
    aws_iam_role_policy_attachment.eks_cni_policy,
    aws_iam_role_policy_attachment.eks_container_registry_policy,
  ]
}

# Launch Template for Node Groups
resource "aws_launch_template" "eks_nodes" {
  for_each = var.enable_eks ? var.eks_node_groups : {}

  name_prefix = "${var.project_name}-${var.environment}-${each.key}-"
  description = "Launch template for ${var.project_name}-${var.environment}-${each.key} EKS node group"

  vpc_security_group_ids = [aws_security_group.eks_nodes[0].id]

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size           = each.value.disk_size
      volume_type           = "gp3"
      iops                  = 3000
      throughput            = 125
      delete_on_termination = true
      encrypted             = true
    }
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
    instance_metadata_tags      = "enabled"
  }

  monitoring {
    enabled = true
  }

  tag_specifications {
    resource_type = "instance"

    tags = merge(
      {
        Name        = "${var.project_name}-${var.environment}-${each.key}-node"
        Environment = var.environment
        Project     = var.project_name
      },
      each.value.tags
    )
  }

  tag_specifications {
    resource_type = "volume"

    tags = merge(
      {
        Name        = "${var.project_name}-${var.environment}-${each.key}-volume"
        Environment = var.environment
        Project     = var.project_name
      },
      each.value.tags
    )
  }

  # User data script for bootstrapping nodes to the EKS cluster
  # IMPORTANT: Must be in MIME multipart format (see user_data.sh.tpl).
  # Plain bash scripts will fail with "User data was not in the MIME multipart format" error.
  user_data = base64encode(templatefile("${path.module}/user_data.sh.tpl", {
    cluster_name         = aws_eks_cluster.main[0].name
    cluster_endpoint     = aws_eks_cluster.main[0].endpoint
    cluster_ca           = aws_eks_cluster.main[0].certificate_authority[0].data
    bootstrap_extra_args = ""
  }))

  tags = {
    Name        = "${var.project_name}-${var.environment}-${each.key}-lt"
    Environment = var.environment
    Project     = var.project_name
  }
}

# CloudWatch Log Group for EKS Cluster
resource "aws_cloudwatch_log_group" "eks_cluster" {
  count = var.enable_eks && length(var.eks_cluster_log_types) > 0 ? 1 : 0

  name              = "/aws/eks/${var.project_name}-${var.environment}/cluster"
  retention_in_days = var.eks_log_retention_days

  tags = {
    Name        = "${var.project_name}-${var.environment}-eks-logs"
    Environment = var.environment
    Project     = var.project_name
  }
}
