output "load_balancer_dns" {
  description = "Public entry point for the application."
  value       = module.compute.alb_dns_name
}

output "evidence_bucket" {
  description = "S3 bucket that replaces local evidence storage."
  value       = module.storage.bucket_name
}

output "database_endpoint" {
  description = "RDS endpoint. Reachable only from the task security group."
  value       = module.database.endpoint
  sensitive   = true
}

output "database_secret_arn" {
  description = "Secrets Manager ARN holding the generated credentials."
  value       = module.database.secret_arn
}

output "app_secret_arn" {
  description = "Secrets Manager ARN whose DATABASE_URL and SECRET_KEY keys are injected into the ECS task."
  value       = module.app_secrets.secret_arn
}

output "ecs_cluster" {
  description = "ECS cluster name."
  value       = module.compute.cluster_name
}

output "migration_command_hint" {
  description = "How to run migrations against the deployed database."
  value       = "Run the task once with the command: python -m alembic upgrade head"
}

# --- Optional pieces (empty / null when the feature is switched off) ----

output "app_url" {
  description = "Where the application is reachable: https://<DOMAIN_NAME> when TLS is on, otherwise the load balancer's own DNS name over HTTP."
  value       = var.domain_name != "" ? "https://${var.domain_name}" : "http://${module.compute.alb_dns_name}"
}

output "certificate_arn" {
  description = "ARN of the certificate the HTTPS listener uses, or null when TLS is disabled."
  value       = module.edge.certificate_arn != "" ? module.edge.certificate_arn : null
}

output "ecr_repository_url" {
  description = "URL of the ECR repository, or null when CREATE_ECR_REPOSITORY is false."
  value       = try(module.ecr[0].repository_url, null)
}

output "alarm_topic_arn" {
  description = "ARN of the SNS topic alarms publish to, or null when no topic is configured."
  value       = local.alarm_action_arn != "" ? local.alarm_action_arn : null
}
