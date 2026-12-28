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
variable "github_owner" {
  type = string
}
variable "github_repo" {
  type = string
}
variable "runner_registration_token_ssm" {
  type = string
}
variable "kubeconfig_ssm" {
  type = string
}
variable "runner_version" {
  description = "GitHub Actions runner version to install"
  type        = string
  default     = "2.330.0"
}
variable "extra_ssm_parameters" {
  description = "Additional SSM parameter paths the runner may read (used by the deploy workflow)"
  type        = list(string)
  default     = []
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

# Amazon Linux 2023 is required: the Actions runner bundles node20, which
# needs glibc >= 2.28. Amazon Linux 2 ships glibc 2.26, so runsvc.sh (the
# systemd service host) fails instantly there.
data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-kernel-*-x86_64"]
  }
}

resource "aws_iam_role" "runner" {
  name = "ai-lab-github-runner-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "runner_ssm" {
  role       = aws_iam_role.runner.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "runner" {
  name = "ai-lab-github-runner-profile"
  role = aws_iam_role.runner.name
}

# Allow the runner to read the registration token (at boot) and the kubeconfig
# (from the deploy workflow) from SSM Parameter Store.
data "aws_caller_identity" "current" {}

resource "aws_iam_role_policy" "runner_get_parameters" {
  name = "ai-lab-runner-get-parameters"
  role = aws_iam_role.runner.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "ssm:GetParameter"
      Resource = concat(
        [
          "${local.ssm_arn_prefix}${var.runner_registration_token_ssm}",
          "${local.ssm_arn_prefix}${var.kubeconfig_ssm}",
        ],
        [for p in var.extra_ssm_parameters : "${local.ssm_arn_prefix}${p}"]
      )
    }]
  })
}

# Airgap image pipeline: the Deploy workflow runs on this runner and stages
# the built app-image tar on S3 (images/ prefix of the documents bucket), then
# points the SSM parameter /ai-lab/app-image/latest at the new key and waits
# for the k8s node's imported marker.
#
# Bucket name computed locally — see the comment on the matching policy in
# modules/k8s_node (avoiding a circular module dependency). Keep in sync with
# modules/s3_documents.
resource "aws_iam_role_policy" "runner_app_image" {
  name = "ai-lab-runner-app-image"
  role = aws_iam_role.runner.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:PutParameter"]
        Resource = "${local.ssm_arn_prefix}/ai-lab/app-image/*"
      },
      {
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "arn:aws:s3:::${local.documents_bucket}/images/*"
      },
    ]
  })
}

locals {
  account_id       = data.aws_caller_identity.current.account_id
  ssm_arn_prefix   = "arn:aws:ssm:${var.region}:${local.account_id}:parameter"
  documents_bucket = "${var.documents_bucket_base}-${local.account_id}"
  runner_dir       = "/home/ec2-user/actions-runner"
  user_data = templatefile("${path.module}/user_data.sh.tpl", {
    region                        = var.region
    github_owner                  = var.github_owner
    github_repo                   = var.github_repo
    runner_registration_token_ssm = var.runner_registration_token_ssm
    runner_dir                    = local.runner_dir
    runner_version                = var.runner_version
  })
}

resource "aws_instance" "runner" {
  ami                    = data.aws_ami.amazon_linux_2023.id
  instance_type          = var.instance_type
  subnet_id              = var.subnet_id
  vpc_security_group_ids = var.security_groups
  iam_instance_profile   = aws_iam_instance_profile.runner.name
  user_data              = base64encode(local.user_data)
  # Bootstrap scripts only run on first boot, and the live instances were
  # hand-patched to match the current user_data during the airgap work —
  # so do NOT force a replacement on every user_data text change (that
  # would churn the whole stack: wiped PVC, re-registered runner needing
  # a fresh token, etc.). To rebuild deliberately:
  #   terraform apply -replace=module.github_runner.aws_instance.runner
  user_data_replace_on_change = false
  key_name                    = var.ssh_key_name

  # Root volume must hold the docker build cache + the docker-save tar of the
  # app image (~1 GB each) while the Deploy workflow stages it to S3.
  root_block_device {
    volume_size = 20
    volume_type = "gp3"
  }

  tags = {
    Name = "ai-lab-github-runner"
  }
}

output "instance_id" { value = aws_instance.runner.id }
output "public_ip" { value = aws_instance.runner.public_ip }
output "private_ip" { value = aws_instance.runner.private_ip }
