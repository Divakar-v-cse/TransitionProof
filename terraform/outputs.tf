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

output "ecs_cluster" {
  description = "ECS cluster name."
  value       = module.compute.cluster_name
}

output "migration_command_hint" {
  description = "How to run migrations against the deployed database."
  value       = "Run the task once with the command: python -m alembic upgrade head"
}
