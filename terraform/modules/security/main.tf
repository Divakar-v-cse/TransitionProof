variable "name" { type = string }
variable "vpc_id" { type = string }
variable "allowed_ingress_cidrs" { type = list(string) }

resource "aws_kms_key" "this" {
  description             = "${var.name} data key"
  enable_key_rotation     = true
  deletion_window_in_days = 7
  tags                    = { Name = "${var.name}-kms" }
}

resource "aws_security_group" "alb" {
  name        = "${var.name}-alb"
  description = "Public entry. Only 443 from the approved ranges."
  vpc_id      = var.vpc_id

  # Ingress is created as a separate rule per CIDR (below) rather than inline, because an
  # inline block with an empty `cidr_blocks` list is a provider error. Standalone rules let
  # "no approved networks" mean "no rule at all" - a real default-deny - instead of forcing
  # a placeholder CIDR into the configuration just to keep Terraform happy.

  egress {
    description = "To the tasks only, via the task security group rule below"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.name}-alb-sg" }
}

# One rule per approved network. 443 only: this load balancer terminates TLS, so no plain
# HTTP ingress exists to forget about.
resource "aws_security_group_rule" "alb_https" {
  count = length(var.allowed_ingress_cidrs)

  type              = "ingress"
  description       = "HTTPS from approved network ${var.allowed_ingress_cidrs[count.index]}"
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
  cidr_blocks       = [var.allowed_ingress_cidrs[count.index]]
  security_group_id = aws_security_group.alb.id
}

resource "aws_security_group" "ecs" {
  name        = "${var.name}-ecs"
  description = "Application tasks. No inbound from the internet."
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-ecs-sg" }
}

resource "aws_security_group_rule" "alb_to_ecs" {
  type                     = "ingress"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.ecs.id
  source_security_group_id = aws_security_group.alb.id
  description              = "Only the load balancer may reach the application port"
}

resource "aws_security_group_rule" "ecs_egress" {
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  security_group_id = aws_security_group.ecs.id
  cidr_blocks       = ["0.0.0.0/0"]
  description       = "Needed for image pulls and AWS API calls"
}

resource "aws_security_group" "rds" {
  name        = "${var.name}-rds"
  description = "Database. Reachable only from application tasks."
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-rds-sg" }
}

resource "aws_security_group_rule" "ecs_to_rds" {
  type                     = "ingress"
  from_port                = 5432
  to_port                  = 5432
  protocol                 = "tcp"
  security_group_id        = aws_security_group.rds.id
  source_security_group_id = aws_security_group.ecs.id
  description              = "PostgreSQL from the tasks only - never 0.0.0.0/0"
}

output "kms_key_arn" { value = aws_kms_key.this.arn }
output "alb_security_group_id" { value = aws_security_group.alb.id }
output "ecs_security_group_id" { value = aws_security_group.ecs.id }
output "rds_security_group_id" { value = aws_security_group.rds.id }
