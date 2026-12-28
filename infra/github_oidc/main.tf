# ---------------------------------------------------------------------------
# GitHub Actions -> AWS OIDC bootstrap (one-time; applied from the laptop).
#
# This creates the role that the "Infra" workflow (.github/workflows/infra.yml)
# assumes to run terraform plan/apply/destroy for the main stack in infra/.
#
# Why a separate root (like infra/backend/): the role must exist before CI can
# operate, and terraform destroy of the main stack must NOT delete the very
# role that is running the destroy.
#
# State: local (this directory) — terraform.tfstate is covered by .gitignore.
# If you ever lose the state file, re-create/import the provider and role in
# the AWS console.
#
# Usage:
#   terraform init
#   terraform apply
#   -> copy the role_arn output into the GitHub repo Actions VARIABLE
#      AWS_INFRA_ROLE_ARN (Settings -> Secrets and variables -> Actions).
# ---------------------------------------------------------------------------

terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_owner" {
  description = "GitHub account/organization that owns the repository"
  type        = string
  default     = "rajeshmulamalla"
}

variable "github_repo" {
  description = "GitHub repository name"
  type        = string
  default     = "ai-lab"
}

# GitHub embeds immutable numeric ids in the OIDC `sub` claim
# (repo:<owner>@<owner_id>/<repo>@<repo_id>:...) — that is the form the
# issued tokens actually carry (verified via CloudTrail). Both ids are
# public data: api.github.com/users/<owner> / api.github.com/repos/<owner>/<repo>
variable "github_owner_id" {
  description = "Numeric GitHub owner id, part of the OIDC sub claim"
  type        = string
  default     = "371555921"
}

variable "github_repo_id" {
  description = "Numeric GitHub repository id, part of the OIDC sub claim"
  type        = string
  default     = "1504746967"
}

variable "infra_environment" {
  description = "GitHub environment used by the Infra workflow's apply/destroy jobs (configure its protection rules in GitHub Settings -> Environments)"
  type        = string
  default     = "infra-ops"
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "ai-lab"
      ManagedBy = "terraform"
    }
  }
}

locals {
  # Both sub claim shapes: GitHub now issues id-bearing subjects
  # (repo:<owner>@<id>/<repo>@<id>:...); the legacy id-less forms are kept
  # too — harmless, and they cover either format appearing.
  repo_sub        = "repo:${var.github_owner}@${var.github_owner_id}/${var.github_repo}@${var.github_repo_id}"
  repo_sub_legacy = "repo:${var.github_owner}/${var.github_repo}"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd",
  ]
}

# Trust: only this repository, only its main branch ref (workflow_dispatch
# defaults to main) and the infra-ops environment jobs. Tokens are short-lived
# OIDC ones — no AWS keys stored in GitHub.
data "aws_iam_policy_document" "trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values = [
        "${local.repo_sub}:ref:refs/heads/main",
        "${local.repo_sub}:environment:${var.infra_environment}",
        "${local.repo_sub_legacy}:ref:refs/heads/main",
        "${local.repo_sub_legacy}:environment:${var.infra_environment}",
      ]
    }
  }
}

resource "aws_iam_role" "github_infra" {
  name               = "ai-lab-github-infra"
  assume_role_policy = data.aws_iam_policy_document.trust.json
}

# Lab trade-off, made explicit: this role can manage the whole account, but it
# is assumable ONLY by this repo's main-branch / infra-ops workflows, with
# short-lived OIDC tokens. For a tighter setup, replace the AWS-managed policy
# with a scoped one enumerating the resources the stack manages.
resource "aws_iam_role_policy_attachment" "admin" {
  role       = aws_iam_role.github_infra.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

output "role_arn" {
  description = "Paste this into the GitHub Actions variable AWS_INFRA_ROLE_ARN"
  value       = aws_iam_role.github_infra.arn
}
