variable "name" { type = string }
variable "region" { type = string }
variable "vpc_id" { type = string }
variable "public_subnet_ids" { type = list(string) }
variable "private_subnet_ids" { type = list(string) }
variable "alb_security_group" { type = string }
variable "task_security_group" { type = string }
variable "container_image" { type = string }
variable "container_cpu" { type = number }
variable "container_memory" { type = number }
variable "desired_count" { type = number }
variable "bucket_name" { type = string }
variable "bucket_arn" { type = string }
variable "kms_key_arn" { type = string }
variable "app_secret_arn" {
  description = "Secrets Manager secret holding DATABASE_URL and SECRET_KEY, injected by ECS."
  type        = string
}
variable "log_group_name" { type = string }

variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener. Empty keeps the stack HTTP-only."
  type        = string
  default     = ""
}

variable "tls_enabled" {
  description = <<-EOT
    True when an HTTPS listener should exist. Derived from variables only: a certificate
    created in the same run has an unknown ARN at plan time, and `count` / `dynamic` cannot
    be driven by an unknown value. The ARN itself may be unknown - it is only an attribute.
  EOT
  type        = bool
  default     = false
}

resource "aws_lb" "this" {
  name               = "${var.name}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [var.alb_security_group]
  subnets            = var.public_subnet_ids
  tags               = { Name = "${var.name}-alb" }
}

resource "aws_lb_target_group" "app" {
  name        = "${var.name}-tg"
  port        = 8000
  protocol    = "HTTP"
  vpc_id      = var.vpc_id
  target_type = "ip"

  health_check {
    path                = "/api/v1/health"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

# Port 80 forwards to the app when there is no certificate, and redirects to 443 when
# there is one. Both behaviours live in one listener: a `dynamic` block is the only way
# to include `redirect` conditionally, because HCL cannot put an `if` around a block.
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = var.tls_enabled ? "redirect" : "forward"
    target_group_arn = var.tls_enabled ? null : aws_lb_target_group.app.arn

    dynamic "redirect" {
      for_each = var.tls_enabled ? [1] : []
      content {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }
}

# Created only when TLS is on: an HTTPS listener without a certificate cannot be built,
# and a plain-HTTP listener on 443 would be worse than no listener at all.
resource "aws_lb_listener" "https" {
  count = var.tls_enabled ? 1 : 0

  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_ecs_cluster" "this" {
  name = "${var.name}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_iam_role" "task_execution" {
  name = "${var.name}-task-execution"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  role       = aws_iam_role.task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# The AWS-managed execution policy covers pulling the image and writing logs. It does NOT
# include Secrets Manager, by design: the execution role can read exactly the secrets named
# here and nothing else.
#
# Two permissions are needed, not one:
#   * secretsmanager:GetSecretValue on the application secret, so the ECS agent can resolve
#     the `secrets` block of the task definition at task start;
#   * kms:Decrypt on the project key, because the secret is encrypted with that customer-
#     managed key (the default aws/secretsmanager key would not need this, a CMK does).
#
# This is the execution role, not the task role: the application itself never calls Secrets
# Manager and keeps no AWS credential in its process.
resource "aws_iam_role_policy" "task_execution_secrets" {
  name = "${var.name}-task-execution-secrets"
  role = aws_iam_role.task_execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = [var.app_secret_arn]
      },
      {
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = [var.kms_key_arn]
      }
    ]
  })
}

resource "aws_iam_role" "task" {
  name = "${var.name}-task"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# What the application's own process is allowed to do once it is running. It reads and
# writes evidence in its bucket and needs the KMS key for S3 server-side encryption; nothing
# else. There is deliberately no Secrets Manager permission here: DATABASE_URL and
# SECRET_KEY are injected into the container by the ECS agent using the *execution* role
# (above), so the application never needs an AWS credential to obtain them, and a compromise
# of the running process cannot read the database master secret.
resource "aws_iam_role_policy" "task" {
  name = "${var.name}-task-policy"
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
        Resource = [var.bucket_arn, "${var.bucket_arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = [var.kms_key_arn]
      }
    ]
  })
}

resource "aws_ecs_task_definition" "app" {
  family                   = "${var.name}-app"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.container_cpu
  memory                   = var.container_memory
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.task.arn

  container_definitions = jsonencode([{
    name      = "backend"
    image     = var.container_image
    essential = true
    portMappings = [{
      containerPort = 8000
      protocol      = "tcp"
    }]
    environment = [
      { name = "ENVIRONMENT", value = "production" },
      # These names are the application's own settings (app/core/config.py), not invented
      # here: STORAGE_BACKEND=s3 plus S3_BUCKET/S3_REGION/S3_PREFIX is what makes the API
      # read and write evidence in the bucket instead of a container-local folder.
      # Without STORAGE_BACKEND the default is "local" and every upload would land on the
      # task's ephemeral disk and vanish with it.
      { name = "STORAGE_BACKEND", value = "s3" },
      { name = "S3_BUCKET", value = var.bucket_name },
      { name = "S3_REGION", value = var.region },
      { name = "S3_PREFIX", value = "evidence" },
      # One JSON object per line: the shape CloudWatch Logs Insights queries.
      { name = "LOG_FORMAT", value = "json" }
    ]
    # These two names are the application's own settings (app/core/config.py) and are the
    # reason the container can start with ENVIRONMENT=production:
    #   DATABASE_URL - a postgresql+psycopg URL with sslmode=require, assembled by the
    #                  database module from the RDS endpoint and the generated password;
    #   SECRET_KEY   - a 64-character random JWT signing key; Settings refuses to start in
    #                  production with the placeholder or with anything under 32 characters.
    # The ECS agent resolves the values through the execution role at task start. They are
    # not visible in `describe-tasks` or in the console's environment list, and they are not
    # written to this task definition in plain text.
    # `:KEY::` selects one JSON key of the secret; the empty version field between the two
    # colons means "the current version" (AWSCURRENT).
    secrets = [
      { name = "DATABASE_URL", valueFrom = "${var.app_secret_arn}:DATABASE_URL::" },
      { name = "SECRET_KEY", valueFrom = "${var.app_secret_arn}:SECRET_KEY::" }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = var.log_group_name
        "awslogs-region"        = var.region
        "awslogs-stream-prefix" = "backend"
      }
    }
  }])

  # ECS rejects a task definition with an empty image only at apply time, after the
  # cluster and everything else exist. Catch it at plan time instead, with a message
  # that says which two variables are in conflict.
  lifecycle {
    precondition {
      condition     = var.container_image != ""
      error_message = "No container image to deploy. Set CONTAINER_IMAGE, or set CREATE_ECR_REPOSITORY=true to create a repository for the image."
    }
  }
}

resource "aws_ecs_service" "app" {
  name            = "${var.name}-service"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.app.arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = var.private_subnet_ids
    security_groups  = [var.task_security_group]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "backend"
    container_port   = 8000
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

output "cluster_name" { value = aws_ecs_cluster.this.name }
output "service_name" { value = aws_ecs_service.app.name }
output "alb_dns_name" { value = aws_lb.this.dns_name }
output "alb_arn_suffix" { value = aws_lb.this.arn_suffix }
output "alb_zone_id" { value = aws_lb.this.zone_id }
