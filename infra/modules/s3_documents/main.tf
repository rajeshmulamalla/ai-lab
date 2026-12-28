variable "k8s_node_role_name" {
  description = "IAM role of the k3s node; app pods use its instance profile (no IRSA on k3s)"
  type        = string
}

variable "bucket_name" {
  description = "Base S3 bucket name for documents (suffixed with the AWS account id for global uniqueness)"
  type        = string
  default     = "ai-lab-documents"
}

variable "queue_name" {
  type    = string
  default = "ai-lab-doc-events"
}

variable "dlq_name" {
  type    = string
  default = "ai-lab-doc-events-dlq"
}

variable "raw_prefix" {
  description = "S3 key prefix that triggers ingestion events"
  type        = string
  default     = "raw/"
}

variable "ssm_prefix" {
  description = "SSM parameter prefix for publishing bucket/queue config to the deploy workflow"
  type        = string
  default     = "/ai-lab/rag"
}

data "aws_caller_identity" "current" {}

locals {
  bucket = "${var.bucket_name}-${data.aws_caller_identity.current.account_id}"
}

# ---------------------------------------------------------------------------
# S3 documents bucket
# ---------------------------------------------------------------------------

resource "aws_s3_bucket" "documents" {
  bucket        = local.bucket
  force_destroy = true # lab: allow clean teardown
  tags          = { Name = "ai-lab-documents" }
}

resource "aws_s3_bucket_public_access_block" "documents" {
  bucket                  = aws_s3_bucket.documents.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "documents" {
  bucket = aws_s3_bucket.documents.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "documents" {
  bucket = aws_s3_bucket.documents.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Airgap deploy pipeline: the runner stages each app-image tar under images/.
# Only the newest one is ever needed (the k8s node imports it and keeps its own
# copy in containerd), so expire old tars quickly to keep the bucket small.
resource "aws_s3_bucket_lifecycle_configuration" "documents" {
  bucket = aws_s3_bucket.documents.id

  rule {
    id     = "expire-image-tars"
    status = "Enabled"
    filter {
      prefix = "images/"
    }
    expiration {
      days = 7
    }
  }
}

# ---------------------------------------------------------------------------
# SQS queue (S3 ObjectCreated events) + dead-letter queue
# ---------------------------------------------------------------------------

resource "aws_sqs_queue" "dlq" {
  name                      = var.dlq_name
  message_retention_seconds = 1209600 # 14 days
  tags                      = { Name = "ai-lab-doc-events-dlq" }
}

resource "aws_sqs_queue" "events" {
  name                       = var.queue_name
  visibility_timeout_seconds = 300 # ingestion (parse/embed/store) may take a while
  receive_wait_time_seconds  = 20  # long polling
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
  tags = { Name = "ai-lab-doc-events" }
}

data "aws_iam_policy_document" "s3_to_sqs" {
  statement {
    effect = "Allow"
    principals {
      type        = "Service"
      identifiers = ["s3.amazonaws.com"]
    }
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.events.arn]
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_s3_bucket.documents.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "events" {
  queue_url = aws_sqs_queue.events.id
  policy    = data.aws_iam_policy_document.s3_to_sqs.json
}

resource "aws_s3_bucket_notification" "documents" {
  bucket = aws_s3_bucket.documents.id

  queue {
    queue_arn     = aws_sqs_queue.events.arn
    events        = ["s3:ObjectCreated:*"]
    filter_prefix = var.raw_prefix
  }

  depends_on = [aws_sqs_queue_policy.events]
}

# ---------------------------------------------------------------------------
# Least-privilege access for the app pods (via the node instance profile)
# ---------------------------------------------------------------------------

resource "aws_iam_role_policy" "documents_access" {
  name = "ai-lab-documents-access"
  role = var.k8s_node_role_name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = "${aws_s3_bucket.documents.arn}/${var.raw_prefix}*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.documents.arn
        Condition = {
          StringLike = { "s3:prefix" = ["${var.raw_prefix}*"] }
        }
      },
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = [aws_sqs_queue.events.arn]
      },
    ]
  })
}

# ---------------------------------------------------------------------------
# Config published for the deploy workflow (runner reads these via SSM)
# ---------------------------------------------------------------------------

resource "aws_ssm_parameter" "bucket" {
  name  = "${var.ssm_prefix}/bucket"
  type  = "String"
  value = local.bucket
  tags  = { Name = "ai-lab-rag-config" }
}

resource "aws_ssm_parameter" "queue_url" {
  name  = "${var.ssm_prefix}/queue-url"
  type  = "String"
  value = aws_sqs_queue.events.url
  tags  = { Name = "ai-lab-rag-config" }
}

output "bucket_name" {
  value = local.bucket
}

output "queue_url" {
  value = aws_sqs_queue.events.url
}

output "ssm_parameter_paths" {
  description = "SSM paths the GitHub runner needs to read (bucket + queue config)"
  value       = [aws_ssm_parameter.bucket.name, aws_ssm_parameter.queue_url.name]
}
