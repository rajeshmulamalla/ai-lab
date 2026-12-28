output "k8s_node_public_ip" {
  value       = module.k8s_node.public_ip
  description = "Public IP of the k3s Kubernetes node. Chatbot/Teams call http://<ip>:30080/webhook/..."
}

output "k8s_node_private_ip" {
  value = module.k8s_node.private_ip
}

output "github_runner_public_ip" {
  value = module.github_runner.public_ip
}

output "kubeconfig_ssm_path" {
  value       = var.kubeconfig_ssm
  description = "SSM SecureString parameter holding the k3s kubeconfig"
}

output "runner_registration_token_ssm_path" {
  value       = var.runner_registration_token_ssm
  description = "SSM SecureString parameter where the GitHub runner token must be stored"
}

output "vpc_id" {
  value = module.network.vpc_id
}

output "documents_bucket" {
  value       = module.s3_documents.bucket_name
  description = "S3 bucket holding the RAG source documents"
}

output "documents_queue_url" {
  value       = module.s3_documents.queue_url
  description = "SQS queue receiving S3 ObjectCreated events for ingestion"
}

output "frontend_url" {
  value       = module.frontend_site.url
  description = "Public HTTPS URL of the chatbot frontend"
}

output "frontend_distribution_id" {
  value       = module.frontend_site.distribution_id
  description = "CloudFront distribution ID for the chatbot frontend"
}
