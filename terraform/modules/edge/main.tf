# Edge: an optional TLS certificate and an optional Route 53 hosted zone.
#
# WHY THIS IS OPTIONAL
# --------------------
# The stack must still deploy - and still plan - with no domain at all: a reviewer with
# no DNS zone gets an HTTP-only load balancer and every resource here is skipped
# (`count = 0`). Supplying a domain turns the same configuration into an HTTPS endpoint:
#
#   * DOMAIN_NAME set, CERTIFICATE_ARN empty  -> an ACM certificate is requested and
#     validated through a Route 53 DNS record (the zone must be given or created);
#   * DOMAIN_NAME set, CERTIFICATE_ARN set    -> that certificate is used as is (it may
#     live in another account or have been issued by a corporate CA);
#   * nothing set                             -> no certificate, no zone, no records.
#
# VALIDATION IS DNS-ONLY, AND IT NEEDS A ZONE
# -------------------------------------------
# ACM issues nothing until the domain owner proves control. With a Route 53 zone in the
# same account that proof is one TXT record; the `aws_acm_certificate_validation`
# resource then blocks the plan/apply until ACM reports ISSUED, so the HTTPS listener can
# never be created with a certificate that is still pending. That is why a certificate
# without a zone is refused up front by a precondition instead of failing twenty minutes
# into an apply.
#
# No credentials, no account ids: everything references resources or variables.

variable "name" {
  description = "Prefix for resource names."
  type        = string
}

variable "domain_name" {
  description = "Hostname the application is served on. Empty disables TLS entirely."
  type        = string
  default     = ""
}

variable "certificate_arn" {
  description = "Existing ACM certificate ARN to use instead of creating one."
  type        = string
  default     = ""
}

variable "route53_zone_id" {
  description = "Existing Route 53 hosted zone for DOMAIN_NAME. Empty means: create one."
  type        = string
  default     = ""
}

variable "create_route53_zone" {
  description = "Create a new hosted zone for ROUTE53_ZONE_NAME when no zone id is given."
  type        = bool
  default     = false
}

variable "route53_zone_name" {
  description = "Apex of the zone to create, e.g. example.com. Only used when create_route53_zone is true."
  type        = string
  default     = ""
}

locals {
  create_certificate = var.domain_name != "" && var.certificate_arn == ""
  create_zone        = var.route53_zone_id == "" && var.create_route53_zone && var.route53_zone_name != ""
  zone_id            = var.route53_zone_id != "" ? var.route53_zone_id : (local.create_zone ? aws_route53_zone.this[0].zone_id : "")
}

resource "aws_route53_zone" "this" {
  count = local.create_zone ? 1 : 0

  name    = var.route53_zone_name
  comment = "Hosted zone for ${var.name}, created by Terraform"

  tags = { Name = "${var.name}-zone" }
}

resource "aws_acm_certificate" "this" {
  count = local.create_certificate ? 1 : 0

  domain_name       = var.domain_name
  validation_method = "DNS"

  tags = { Name = "${var.name}-cert" }

  lifecycle {
    create_before_destroy = true

    precondition {
      condition     = local.zone_id != "" || var.create_route53_zone
      error_message = "DOMAIN_NAME is set without CERTIFICATE_ARN, so ACM needs a DNS validation record. Set ROUTE53_ZONE_ID (an existing zone) or CREATE_ROUTE53_ZONE=true with ROUTE53_ZONE_NAME."
    }
  }
}

# The DNS record ACM asks for, read from the certificate's own validation options.
#
# `count`, not `for_each`: the validation options are only known after the certificate is
# requested, and Terraform cannot plan a `for_each` keyed by a value that does not exist
# yet. This certificate covers exactly one name (DOMAIN_NAME), so one record is correct.
resource "aws_route53_record" "validation" {
  count = local.create_certificate ? 1 : 0

  allow_overwrite = true
  zone_id         = local.zone_id
  name            = tolist(aws_acm_certificate.this[0].domain_validation_options)[0].resource_record_name
  type            = tolist(aws_acm_certificate.this[0].domain_validation_options)[0].resource_record_type
  records         = [tolist(aws_acm_certificate.this[0].domain_validation_options)[0].resource_record_value]
  ttl             = 60
}

resource "aws_acm_certificate_validation" "this" {
  count = local.create_certificate ? 1 : 0

  certificate_arn         = aws_acm_certificate.this[0].arn
  validation_record_fqdns = aws_route53_record.validation[*].fqdn

  # Validation is a wait, not a resource: it returns only once ACM reports ISSUED.
  timeouts {
    create = "15m"
  }
}

output "certificate_arn" {
  description = "Certificate for the HTTPS listener, or empty when TLS is disabled."
  value = (
    var.certificate_arn != ""
    ? var.certificate_arn
    : (local.create_certificate ? aws_acm_certificate_validation.this[0].certificate_arn : "")
  )
}

output "zone_id" {
  description = "Hosted zone id to create records in, or empty when no zone is managed here."
  value       = local.zone_id
}

output "dns_enabled" {
  description = "True when DOMAIN_NAME is set and a Route 53 zone is available."
  value       = var.domain_name != "" && local.zone_id != ""
}
