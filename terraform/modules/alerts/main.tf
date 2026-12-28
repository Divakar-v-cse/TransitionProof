# Alerts: an optional SNS topic that CloudWatch alarms publish to.
#
# WHY OPTIONAL
# ------------
# The monitoring module has always accepted an alarm action ARN; the root module simply
# passed "". That kept the stack deployable without a notification channel, but meant the
# alarms were recorded and nobody was told. This module closes that gap without making a
# topic mandatory: create one here, or bring your own ARN, or leave both unset and the
# alarms stay silent (still visible in the console and still in state).
#
# EMAIL SUBSCRIPTIONS ARE OPT-IN AND UNCONFIRMED BY TERRAFORM
# ----------------------------------------------------------
# `alarm_email` adds an email subscription. AWS sends a confirmation link and the
# subscription stays "PendingConfirmation" until a human clicks it - Terraform cannot
# click it, and this module does not pretend otherwise. Everything else (SNS -> Lambda,
# SNS -> chat webhook) is added later by subscribing to `topic_arn`.

variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "alarm_email" {
  description = "Optional email address to notify. Empty adds no subscription."
  type        = string
  default     = ""
}

resource "aws_sns_topic" "alarms" {
  name              = "${var.name}-alarms"
  kms_master_key_id = "alias/aws/sns"

  tags = { Name = "${var.name}-alarms" }
}

resource "aws_sns_topic_subscription" "email" {
  count = var.alarm_email != "" ? 1 : 0

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

output "topic_arn" {
  description = "ARN to pass as the CloudWatch alarm action."
  value       = aws_sns_topic.alarms.arn
}
