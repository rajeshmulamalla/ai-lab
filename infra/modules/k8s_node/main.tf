variable "region" {
  type = string
}
variable "subnet_id" {
  type = string
}
variable "instance_type" {
  type    = string
  default = "t3.micro"
}
variable "kubeconfig_ssm" {
  type = string
}
variable "security_groups" {
  type = list(string)
}
variable "ssh_key_name" {
  type    = string
  default = null
}
variable "documents_bucket_base" {
  description = "Base S3 bucket name for documents (suffixed with AWS account ID); must match modules/s3_documents"
  type        = string
  default     = "ai-lab-documents"
}

# Amazon Linux 2023 is required: current k3s versions (v1.31+) require
# cgroup v2 for kubelet; Amazon Linux 2 boots with cgroup v1 and kubelet
# refuses to start ("kubelet is configured to not run on a host using
# cgroup v1"). AL2023 boots with cgroup v2 (kernel 6.1).
data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-kernel-*-x86_64"]
  }
}

resource "aws_iam_role" "k8s_node" {
  name = "ai-lab-k8s-node-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "k8s_node_ssm" {
  role       = aws_iam_role.k8s_node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "k8s_node_ec2ro" {
  role       = aws_iam_role.k8s_node.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ReadOnlyAccess"
}

# Allow the node to publish its kubeconfig to SSM (used by user_data)
data "aws_caller_identity" "current" {}

resource "aws_iam_role_policy" "k8s_node_put_parameter" {
  name = "ai-lab-k8s-node-put-parameter"
  role = aws_iam_role.k8s_node.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "ssm:PutParameter"
      Resource = "${local.ssm_arn_prefix}${var.kubeconfig_ssm}"
    }]
  })
}

# Airgap image pipeline: the node reads the S3 key of the newest app-image
# tar from SSM, downloads it from the documents bucket (images/ prefix) and
# publishes the imported marker back to SSM.
#
# The bucket name is computed locally ("<base>-<account_id>") rather than
# passed in from the s3_documents module: that module already depends on this
# one (it attaches policies to this node's IAM role), so a reverse reference
# would be a circular dependency. Keep in sync with modules/s3_documents.
resource "aws_iam_role_policy" "k8s_node_app_image" {
  name = "ai-lab-k8s-node-app-image"
  role = aws_iam_role.k8s_node.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "${local.ssm_arn_prefix}/ai-lab/app-image/latest"
      },
      {
        Effect   = "Allow"
        Action   = "ssm:PutParameter"
        Resource = "${local.ssm_arn_prefix}/ai-lab/app-image/imported"
      },
      {
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "arn:aws:s3:::${local.documents_bucket}/images/*"
      },
    ]
  })
}

resource "aws_iam_instance_profile" "k8s_node" {
  name = "ai-lab-k8s-node-profile"
  role = aws_iam_role.k8s_node.name
}

locals {
  account_id       = data.aws_caller_identity.current.account_id
  ssm_arn_prefix   = "arn:aws:ssm:${var.region}:${local.account_id}:parameter"
  documents_bucket = "${var.documents_bucket_base}-${local.account_id}"

  user_data = templatefile("${path.module}/user_data.sh.tpl", {
    region           = var.region
    kubeconfig_ssm   = var.kubeconfig_ssm
    documents_bucket = local.documents_bucket
  })
}

resource "aws_instance" "k8s_node" {
  ami                    = data.aws_ami.amazon_linux_2023.id
  instance_type          = var.instance_type
  subnet_id              = var.subnet_id
  vpc_security_group_ids = var.security_groups
  iam_instance_profile   = aws_iam_instance_profile.k8s_node.name
  user_data              = base64encode(local.user_data)
  # Bootstrap scripts only run on first boot, and the live instances were
  # hand-patched to match the current user_data during the airgap work —
  # so do NOT force a replacement on every user_data text change (that
  # would wipe the node's PVC and require a full app redeploy). To rebuild
  # deliberately:
  #   terraform apply -replace=module.k8s_node.aws_instance.k8s_node
  user_data_replace_on_change = false
  key_name                    = var.ssh_key_name

  # Root volume must be large enough for k3s + the imported app-image tar
  # (~1 GB) plus the image (~1 GB) in containerd.
  root_block_device {
    volume_size = 20
    volume_type = "gp3"
  }

  tags = {
    Name = "ai-lab-k8s-node"
  }
}

output "instance_id" { value = aws_instance.k8s_node.id }
output "public_ip" { value = aws_instance.k8s_node.public_ip }
output "private_ip" { value = aws_instance.k8s_node.private_ip }
output "iam_role_name" { value = aws_iam_role.k8s_node.name }
