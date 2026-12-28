# DNS: point DOMAIN_NAME at the load balancer with an ALIAS record.
#
# WHY ALIAS AND NOT A CNAME
# -------------------------
# An ALIAS record is answered by Route 53 directly with the load balancer's addresses: it
# works at the zone apex (a CNAME cannot), costs nothing to resolve, and inherits the
# health of the target. `evaluate_target_health = true` is what makes Route 53 stop
# answering with an unhealthy load balancer.
#
# ENABLED BY THE CALLER, NOT BY A COMPUTED VALUE
# ----------------------------------------------
# `count` is driven by a boolean the root module derives from *variables* only. If the
# count depended on the zone id, a zone created in the same run would make that id unknown
# at plan time and Terraform would refuse to decide how many records to create.
#
# The zone id itself may be unknown at plan - that is fine, it is only an attribute.

variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "enabled" {
  description = "Create the record. Must be a value known at plan time (see the header)."
  type        = bool
  default     = false
}

variable "zone_id" {
  description = "Hosted zone to create the record in."
  type        = string
  default     = ""
}

variable "record_name" {
  description = "Fully qualified hostname for the application, e.g. app.example.com."
  type        = string
  default     = ""
}

variable "alb_dns_name" {
  description = "DNS name of the load balancer."
  type        = string
  default     = ""
}

variable "alb_zone_id" {
  description = "Canonical hosted zone id of the load balancer (ALIAS targets need it)."
  type        = string
  default     = ""
}

resource "aws_route53_record" "app" {
  # Only `enabled` decides the count: the zone id and the load balancer's DNS name are
  # computed by resources in this same run and are unknown at plan time. Using them in
  # the count would stop the plan with "cannot predict how many instances will be
  # created" - the record simply takes them as attributes.
  count = var.enabled ? 1 : 0

  zone_id = var.zone_id
  name    = var.record_name
  type    = "A"

  alias {
    name                   = var.alb_dns_name
    zone_id                = var.alb_zone_id
    evaluate_target_health = true
  }

  allow_overwrite = false
}

output "record_fqdn" {
  description = "The hostname that now points at the load balancer (empty when DNS is off)."
  value       = var.enabled ? var.record_name : ""
}
