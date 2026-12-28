terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }

  # ========================================================================
  # Backend (S3 + DynamoDB) for remote state with locking.
  #
  # Step 1: apply infra/backend/  (creates the S3 bucket + DynamoDB table)
  # Step 2: uncomment the block below, update bucket/key/region/table, then
  #         run `terraform init -migrate-state` and `terraform apply`.
  # ========================================================================
  # backend "s3" {
  #   bucket         = "ai-lab-terraform-state"      # must be globally unique
  #   key            = "ai-lab/main.tfstate"
  #   region         = "us-east-1"
  #   dynamodb_table = "ai-lab-terraform-locks"
  #   encrypt        = true
  # }
}

variable "region" {
  description = "AWS region (must be free-tier eligible, e.g. us-east-1)"
  type        = string
  default     = "us-east-1"
}

variable "availability_zones" {
  description = "AZs to place the two public subnets in"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "instance_type" {
  description = "EC2 instance type for both k8s node and GitHub runner"
  type        = string
  default     = "t3.micro"
}

variable "github_owner" {
  description = "GitHub account/organization that owns the repository"
  type        = string
}

variable "github_repo" {
  description = "GitHub repository name"
  type        = string
}

variable "ssh_key_name" {
  description = "Optional EC2 key pair name for SSH access"
  type        = string
  default     = null
}

variable "runner_registration_token_ssm" {
  description = "SSM parameter holding the GitHub runner registration token"
  type        = string
  default     = "/ai-lab/runner/registration-token"
}

variable "kubeconfig_ssm" {
  description = "SSM parameter where the k3s kubeconfig is published"
  type        = string
  default     = "/ai-lab/k3s/kubeconfig"
}

provider "aws" {
  region = var.region
}

module "network" {
  source   = "./modules/network"
  region   = var.region
  vpc_cidr = "10.0.0.0/16"
  azs      = var.availability_zones
}

module "k8s_node" {
  source          = "./modules/k8s_node"
  region          = var.region
  subnet_id       = module.network.public_subnet_ids[0]
  instance_type   = var.instance_type
  kubeconfig_ssm  = var.kubeconfig_ssm
  security_groups = [module.network.k8s_node_sg_id]
  ssh_key_name    = var.ssh_key_name
}

module "github_runner" {
  source                        = "./modules/github_runner"
  region                        = var.region
  subnet_id                     = module.network.public_subnet_ids[1]
  instance_type                 = var.instance_type
  github_owner                  = var.github_owner
  github_repo                   = var.github_repo
  runner_registration_token_ssm = var.runner_registration_token_ssm
  kubeconfig_ssm                = var.kubeconfig_ssm
  extra_ssm_parameters          = module.s3_documents.ssm_parameter_paths
  security_groups               = [module.network.runner_sg_id]
  ssh_key_name                  = var.ssh_key_name
}

# Agentic RAG additions (Phase 2): documents bucket + event queue
module "s3_documents" {
  source             = "./modules/s3_documents"
  k8s_node_role_name = module.k8s_node.iam_role_name
}

# Static React + Vite chatbot frontend (private S3 + CloudFront OAC)
module "frontend_site" {
  source = "./modules/frontend_site"
}
