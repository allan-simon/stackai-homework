# Security Groups for EKS

# EKS Cluster Security Group
resource "aws_security_group" "eks_cluster" {
  count = var.enable_eks ? 1 : 0

  name        = "${var.project_name}-${var.environment}-eks-cluster-sg"
  description = "Security group for EKS cluster control plane"
  vpc_id      = module.vpc.vpc_id

  tags = {
    Name        = "${var.project_name}-${var.environment}-eks-cluster-sg"
    Environment = var.environment
    Project     = var.project_name
  }
}

# Allow cluster to communicate with worker nodes
resource "aws_security_group_rule" "cluster_to_nodes" {
  count = var.enable_eks ? 1 : 0

  type                     = "egress"
  from_port                = 0
  to_port                  = 65535
  protocol                 = "-1"
  security_group_id        = aws_security_group.eks_cluster[0].id
  source_security_group_id = aws_security_group.eks_nodes[0].id
  description              = "Allow cluster to communicate with worker nodes"
}

# Allow HTTPS traffic to cluster API
resource "aws_security_group_rule" "cluster_api_https" {
  count = var.enable_eks ? 1 : 0

  type              = "ingress"
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
  security_group_id = aws_security_group.eks_cluster[0].id
  cidr_blocks       = var.eks_api_access_cidrs
  description       = "Allow HTTPS traffic to cluster API"
}

# EKS Node Security Group
resource "aws_security_group" "eks_nodes" {
  count = var.enable_eks ? 1 : 0

  name        = "${var.project_name}-${var.environment}-eks-nodes-sg"
  description = "Security group for EKS worker nodes"
  vpc_id      = module.vpc.vpc_id

  tags = {
    Name                                                         = "${var.project_name}-${var.environment}-eks-nodes-sg"
    Environment                                                  = var.environment
    Project                                                      = var.project_name
    "kubernetes.io/cluster/${var.project_name}-${var.environment}" = "owned"
  }
}

# Allow nodes to communicate with each other
resource "aws_security_group_rule" "nodes_internal" {
  count = var.enable_eks ? 1 : 0

  type                     = "ingress"
  from_port                = 0
  to_port                  = 65535
  protocol                 = "-1"
  security_group_id        = aws_security_group.eks_nodes[0].id
  source_security_group_id = aws_security_group.eks_nodes[0].id
  description              = "Allow nodes to communicate with each other"
}

# Allow nodes to communicate with cluster
resource "aws_security_group_rule" "nodes_to_cluster" {
  count = var.enable_eks ? 1 : 0

  type                     = "ingress"
  from_port                = 443
  to_port                  = 443
  protocol                 = "tcp"
  security_group_id        = aws_security_group.eks_nodes[0].id
  source_security_group_id = aws_security_group.eks_cluster[0].id
  description              = "Allow worker nodes to communicate with cluster API"
}

# Allow cluster to communicate with nodes on kubelet port
resource "aws_security_group_rule" "cluster_to_nodes_kubelet" {
  count = var.enable_eks ? 1 : 0

  type                     = "ingress"
  from_port                = 10250
  to_port                  = 10250
  protocol                 = "tcp"
  security_group_id        = aws_security_group.eks_nodes[0].id
  source_security_group_id = aws_security_group.eks_cluster[0].id
  description              = "Allow cluster to communicate with nodes on kubelet port"
}

# Allow all outbound traffic from nodes
resource "aws_security_group_rule" "nodes_egress" {
  count = var.enable_eks ? 1 : 0

  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  security_group_id = aws_security_group.eks_nodes[0].id
  cidr_blocks       = ["0.0.0.0/0"]
  description       = "Allow all outbound traffic from nodes"
}

# Allow NodePort services (30000-32767)
resource "aws_security_group_rule" "nodes_nodeport" {
  count = var.enable_eks && var.enable_nodeport_access ? 1 : 0

  type              = "ingress"
  from_port         = 30000
  to_port           = 32767
  protocol          = "tcp"
  security_group_id = aws_security_group.eks_nodes[0].id
  cidr_blocks       = [module.vpc.vpc_cidr_block]
  description       = "Allow NodePort services from within VPC"
}
