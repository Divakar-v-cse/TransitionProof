variable "name" { type = string }
variable "region" { type = string }
variable "cluster_name" { type = string }
variable "service_name" { type = string }
variable "alb_arn_suffix" { type = string }
variable "db_instance_id" { type = string }
variable "alarm_action_arn" {
  type        = string
  description = "Optional SNS topic ARN. An empty string disables notifications."
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/ecs/${var.name}"
  retention_in_days = 30
  tags              = { Name = "${var.name}-logs" }
}

resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  alarm_name          = "${var.name}-alb-5xx"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "HTTPCode_ELB_5XX_Count"
  namespace           = "AWS/ApplicationELB"
  period              = 300
  statistic           = "Sum"
  threshold           = 5
  alarm_description   = "The load balancer is returning server errors."
  dimensions          = { LoadBalancer = var.alb_arn_suffix }
  alarm_actions       = var.alarm_action_arn == "" ? [] : [var.alarm_action_arn]
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "unhealthy_hosts" {
  alarm_name          = "${var.name}-unhealthy-hosts"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "UnHealthyHostCount"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  statistic           = "Average"
  threshold           = 0
  alarm_description   = "At least one task is failing its health check."
  dimensions          = { LoadBalancer = var.alb_arn_suffix }
  alarm_actions       = var.alarm_action_arn == "" ? [] : [var.alarm_action_arn]
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  alarm_name          = "${var.name}-db-cpu"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "CPUUtilization"
  namespace           = "AWS/RDS"
  period              = 300
  statistic           = "Average"
  threshold           = 80
  alarm_description   = "Database CPU above 80 percent for 15 minutes."
  dimensions          = { DBInstanceIdentifier = var.db_instance_id }
  alarm_actions       = var.alarm_action_arn == "" ? [] : [var.alarm_action_arn]
  treat_missing_data  = "notBreaching"
}

output "log_group_name" { value = aws_cloudwatch_log_group.app.name }
