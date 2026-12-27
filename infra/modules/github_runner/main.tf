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
          "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${var.runner_registration_token_ssm}",
          "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${var.kubeconfig_ssm}",
        ],
        [for p in var.extra_ssm_parameters : "arn:aws:ssm:${var.region}:${data.aws_caller_identity.current.account_id}:parameter${p}"]
      )
    }]
  })
}

locals {
  runner_dir = "/home/ec2-user/actions-runner"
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
  # Bootstrap scripts only run on first boot, so user_data changes must
  # replace the instance for them to take effect.
  user_data_replace_on_change = true
  key_name               = var.ssh_key_name

  tags = {
    Name = "ai-lab-github-runner"
  }
}

output "instance_id" { value = aws_instance.runner.id }
output "public_ip" { value = aws_instance.runner.public_ip }
output "private_ip" { value = aws_instance.runner.private_ip }
