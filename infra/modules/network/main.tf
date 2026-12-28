variable "region" {
  description = "AWS region for the VPC"
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
}

variable "azs" {
  description = "Availability zones for the public subnets"
  type        = list(string)
}

variable "ssh_ingress_cidrs" {
  description = "CIDR blocks allowed to SSH into the runner and k8s node (narrow to your IP in production)"
  type        = list(string)
  default     = []
  # SSH is dead weight unless an EC2 key pair exists (ssh_key_name). Access the
  # hosts via SSM Session Manager instead — no open port needed.
}

variable "nodeport_ports" {
  description = "NodePorts the app actually uses (narrowed from the whole 30000-32767 range)"
  type        = list(number)
  default     = [30080]
}

variable "nodeport_ingress_cidrs" {
  description = "CIDR blocks allowed to reach Kubernetes NodePorts (webhook endpoints)"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true
  tags                 = { Name = "ai-lab-vpc" }
}

resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "ai-lab-igw" }
}

resource "aws_subnet" "public" {
  count                   = length(var.azs)
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index + 1)
  availability_zone       = var.azs[count.index]
  map_public_ip_on_launch = true
  tags                    = { Name = "ai-lab-public-${var.azs[count.index]}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.igw.id
  }
  tags = { Name = "ai-lab-public-rt" }
}

resource "aws_route_table_association" "public" {
  count          = length(var.azs)
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "runner" {
  name_prefix = "ai-lab-runner-"
  vpc_id      = aws_vpc.main.id

  # SSH only opens if cidrs are set (key pair required); SSM is the access path
  dynamic "ingress" {
    for_each = length(var.ssh_ingress_cidrs) > 0 ? [1] : []
    content {
      description = "SSH"
      from_port   = 22
      to_port     = 22
      protocol    = "tcp"
      cidr_blocks = var.ssh_ingress_cidrs
    }
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "ai-lab-runner-sg" }
}

resource "aws_security_group" "k8s_node" {
  name_prefix = "ai-lab-k8s-node-"
  vpc_id      = aws_vpc.main.id

  # SSH only opens if cidrs are set (key pair required); SSM is the access path
  dynamic "ingress" {
    for_each = length(var.ssh_ingress_cidrs) > 0 ? [1] : []
    content {
      description = "SSH"
      from_port   = 22
      to_port     = 22
      protocol    = "tcp"
      cidr_blocks = var.ssh_ingress_cidrs
    }
  }

  ingress {
    description     = "Kubernetes API from GitHub Actions runner"
    from_port       = 6443
    to_port         = 6443
    protocol        = "tcp"
    security_groups = [aws_security_group.runner.id]
  }

  # Narrow the NodePort surface to what the app actually serves; nothing else
  # listens on the 30000-32767 range.
  dynamic "ingress" {
    for_each = var.nodeport_ports
    content {
      description = "NodePort ${ingress.value} (webhook endpoints exposed externally)"
      from_port   = ingress.value
      to_port     = ingress.value
      protocol    = "tcp"
      cidr_blocks = var.nodeport_ingress_cidrs
    }
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "ai-lab-k8s-node-sg" }
}

output "vpc_id" { value = aws_vpc.main.id }
output "public_subnet_ids" { value = aws_subnet.public[*].id }
output "k8s_node_sg_id" { value = aws_security_group.k8s_node.id }
output "runner_sg_id" { value = aws_security_group.runner.id }
