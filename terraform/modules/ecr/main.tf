# ECR: an optional private registry for the backend image.
#
# WHY OPTIONAL
# ------------
# The repository has always been able to deploy an image built anywhere (`CONTAINER_IMAGE`
# defaults to the GHCR reference). Creating a registry is a choice: it keeps the image in
# the same account as the cluster, removes a cross-registry pull, and adds scanning. Off
# by default so an existing pipeline keeps working unchanged.
#
# WHAT IS TURNED ON, AND WHY
# --------------------------
#   * `image_tag_mutability = "IMMUTABLE"` - a tag such as `v1.4.0` can never be
#     overwritten, so "what is running" has one answer;
#   * `scan_on_push = true` - every push is scanned for known vulnerabilities;
#   * a lifecycle policy that expires untagged images after 14 days - every CI run that
#     builds a throw-away image would otherwise pay for storage forever;
#   * KMS encryption with the stack's key rather than the AWS-managed one.
#
# The task execution role already carries AmazonECSTaskExecutionRolePolicy, which
# includes the ECR pull actions; no extra policy is needed for Fargate to pull from here.

variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "kms_key_arn" {
  description = "KMS key used to encrypt image layers at rest."
  type        = string
}

resource "aws_ecr_repository" "this" {
  name                 = "${var.name}/backend"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }

  tags = { Name = "${var.name}-ecr" }
}

resource "aws_ecr_lifecycle_policy" "this" {
  repository = aws_ecr_repository.this.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images after 14 days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 14
        }
        action = { type = "expire" }
      }
    ]
  })
}

output "repository_url" {
  description = "Registry URL to push to, without a tag."
  value       = aws_ecr_repository.this.repository_url
}
