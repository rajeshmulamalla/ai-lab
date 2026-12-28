variable "bucket_name" {
  description = "Base S3 bucket name for the static frontend site (suffixed with AWS account ID for global uniqueness)"
  type        = string
  default     = "ai-lab-frontend"
}

variable "ssm_prefix" {
  description = "SSM parameter prefix publishing frontend deployment targets"
  type        = string
  default     = "/ai-lab/frontend"
}

variable "price_class" {
  description = "CloudFront price class (PriceClass_100 = US, Canada, Europe)"
  type        = string
  default     = "PriceClass_100"
}

data "aws_caller_identity" "current" {}

locals {
  bucket = "${var.bucket_name}-${data.aws_caller_identity.current.account_id}"
}

# ---------------------------------------------------------------------------
# Private S3 bucket (served exclusively through CloudFront OAC)
# ---------------------------------------------------------------------------

resource "aws_s3_bucket" "frontend" {
  bucket        = local.bucket
  force_destroy = true # lab: allow clean teardown
  tags          = { Name = "ai-lab-frontend" }
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket                  = aws_s3_bucket.frontend.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "frontend" {
  bucket = aws_s3_bucket.frontend.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# ---------------------------------------------------------------------------
# CloudFront Origin Access Control + Distribution
# ---------------------------------------------------------------------------

resource "aws_cloudfront_origin_access_control" "frontend" {
  name                              = "ai-lab-frontend-oac"
  description                       = "OAC for private ai-lab frontend S3 bucket"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# AWS managed CachingOptimized policy
data "aws_cloudfront_cache_policy" "caching_optimized" {
  name = "Managed-CachingOptimized"
}

resource "aws_cloudfront_distribution" "frontend" {
  enabled             = true
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  price_class         = var.price_class
  comment             = "ai-lab React chatbot frontend"

  origin {
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_id                = "s3-frontend"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  default_cache_behavior {
    target_origin_id       = "s3-frontend"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD"]
    compress               = true
    cache_policy_id        = data.aws_cloudfront_cache_policy.caching_optimized.id
  }

  # SPA fallback: serve index.html for client-side routes
  custom_error_response {
    error_code            = 403
    response_code         = 200
    response_page_path    = "/index.html"
    error_caching_min_ttl = 0
  }

  custom_error_response {
    error_code            = 404
    response_code         = 200
    response_page_path    = "/index.html"
    error_caching_min_ttl = 0
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  tags = { Name = "ai-lab-frontend-cdn" }
}

data "aws_iam_policy_document" "allow_cloudfront" {
  statement {
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.frontend.arn}/*"]

    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.frontend.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "frontend" {
  bucket = aws_s3_bucket.frontend.id
  policy = data.aws_iam_policy_document.allow_cloudfront.json
}

# ---------------------------------------------------------------------------
# SSM parameters for the frontend-deploy workflow
# ---------------------------------------------------------------------------

resource "aws_ssm_parameter" "bucket" {
  name  = "${var.ssm_prefix}/bucket"
  type  = "String"
  value = local.bucket
  tags  = { Name = "ai-lab-frontend-config" }
}

resource "aws_ssm_parameter" "distribution_id" {
  name  = "${var.ssm_prefix}/distribution-id"
  type  = "String"
  value = aws_cloudfront_distribution.frontend.id
  tags  = { Name = "ai-lab-frontend-config" }
}

resource "aws_ssm_parameter" "url" {
  name  = "${var.ssm_prefix}/url"
  type  = "String"
  value = "https://${aws_cloudfront_distribution.frontend.domain_name}"
  tags  = { Name = "ai-lab-frontend-config" }
}

output "bucket_name" {
  value       = local.bucket
  description = "Private S3 bucket holding the built React SPA"
}

output "distribution_id" {
  value       = aws_cloudfront_distribution.frontend.id
  description = "CloudFront distribution ID (for cache invalidations)"
}

output "distribution_domain_name" {
  value       = aws_cloudfront_distribution.frontend.domain_name
  description = "CloudFront domain name"
}

output "url" {
  value       = "https://${aws_cloudfront_distribution.frontend.domain_name}"
  description = "Public HTTPS URL of the chatbot frontend"
}

output "ssm_parameter_paths" {
  value = [
    aws_ssm_parameter.bucket.name,
    aws_ssm_parameter.distribution_id.name,
    aws_ssm_parameter.url.name,
  ]
}
