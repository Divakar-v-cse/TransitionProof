variable "aws_region" {
  description = "Region to deploy into."
  type        = string
  default     = "ap-south-1"

  validation {
    condition     = can(regex("^[a-z]{2}-[a-z]+-[0-9]$", var.aws_region))
    error_message = "Use an AWS region identifier such as ap-south-1."
  }
}

variable "project_name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "transitionproof"

  validation {
    condition     = can(regex("^[a-z0-9-]{3,30}$", var.project_name))
    error_message = "Lower-case letters, digits and hyphens only, 3-30 characters."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "development"

  validation {
    condition     = contains(["development", "staging"], var.environment)
    error_message = "Only development and staging are defined in this repository."
  }
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "Must be a valid IPv4 CIDR block."
  }
}

variable "az_count" {
  description = "How many availability zones to spread across."
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 3
    error_message = "Use 2 or 3 zones: one zone offers no resilience, four is rarely allowed."
  }
}

variable "container_image" {
  description = <<-EOT
    Backend image reference (registry/name:tag). Empty means: use the ECR repository
    created by CREATE_ECR_REPOSITORY=true, and if there is none, the GHCR image this
    template has always deployed (ghcr.io/divakar-v-cse/transitionproof-backend:latest).
  EOT
  type        = string
  default     = ""
}

variable "create_ecr_repository" {
  description = "Create a private ECR repository for the backend image (immutable tags, scan on push)."
  type        = bool
  default     = false
}

# --- Optional TLS / DNS ------------------------------------------------
variable "domain_name" {
  description = <<-EOT
    Hostname the application is served on, e.g. app.example.com. Empty (the default) keeps
    the deployment HTTP-only and creates no certificate, zone or DNS record.
  EOT
  type        = string
  default     = ""

  validation {
    condition     = var.domain_name == "" || can(regex("^([a-z0-9-]+\\.)+[a-z]{2,}$", lower(var.domain_name)))
    error_message = "DOMAIN_NAME must be a lower-case DNS name such as app.example.com, or empty."
  }
}

variable "certificate_arn" {
  description = "Existing ACM certificate ARN. When empty and DOMAIN_NAME is set, a certificate is requested and DNS-validated."
  type        = string
  default     = ""
}

variable "route53_zone_id" {
  description = "Existing Route 53 hosted zone for DOMAIN_NAME. Empty means: create one (see CREATE_ROUTE53_ZONE)."
  type        = string
  default     = ""
}

variable "create_route53_zone" {
  description = "Create a hosted zone named ROUTE53_ZONE_NAME when no zone id is supplied."
  type        = bool
  default     = false
}

variable "route53_zone_name" {
  description = "Apex of the zone to create, e.g. example.com. Required only with CREATE_ROUTE53_ZONE=true."
  type        = string
  default     = ""
}

# --- Optional alarm notifications --------------------------------------
variable "create_alarm_topic" {
  description = "Create an SNS topic the CloudWatch alarms publish to."
  type        = bool
  default     = false
}

variable "alarm_sns_topic_arn" {
  description = "Existing SNS topic ARN for alarm actions. Wins over CREATE_ALARM_TOPIC. Empty and false = alarms are recorded silently."
  type        = string
  default     = ""
}

variable "alarm_email" {
  description = "Email address subscribed to the created alarm topic. AWS sends a confirmation link; until it is clicked nothing is delivered."
  type        = string
  default     = ""
}

variable "container_cpu" {
  description = "Fargate CPU units. 256 is the smallest Fargate task."
  type        = number
  default     = 512
}

variable "container_memory" {
  description = "Fargate memory in MiB. Must pair with the CPU value per AWS rules."
  type        = number
  default     = 1024
}

variable "desired_count" {
  description = "Number of running tasks."
  type        = number
  default     = 2
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Initial database name."
  type        = string
  default     = "transitionproof"
}

variable "db_username" {
  description = "Master username. The password is generated, never supplied."
  type        = string
  default     = "tpadmin"
}

variable "allowed_ingress_cidrs" {
  description = <<-EOT
    CIDRs allowed to reach the load balancer on 443. REQUIRED: there is deliberately no
    default, because only you know your office or VPN range.

    An empty list is a valid answer and means "deny everyone" - no ingress rule is created
    at all. That is the safe starting point: the stack deploys, nothing is reachable, and
    access is opened deliberately, one network at a time.

    Documentation ranges such as 203.0.113.0/24 (TEST-NET-3) are never a real answer here;
    they exist for examples only and resolve to nothing.
  EOT
  type        = list(string)

  validation {
    condition     = !contains(var.allowed_ingress_cidrs, "0.0.0.0/0")
    error_message = "Do not expose the load balancer to the whole internet from this template."
  }

  validation {
    condition     = alltrue([for cidr in var.allowed_ingress_cidrs : can(cidrhost(cidr, 0))])
    error_message = "Every entry must be a valid IPv4 CIDR block, for example 198.51.100.0/24."
  }
}

variable "availability_zones" {
  description = <<-EOT
    Optional explicit zone list, e.g. ["ap-south-1a", "ap-south-1b"].

    Leave it empty (the default) for a real deployment: the networking module then asks
    AWS which zones are available, which is the correct answer on the day you apply.

    Supplying the list removes that API call, which is the only read a `terraform plan`
    would otherwise need. That is what lets a plan run with no AWS credentials at all -
    in CI, or for a reviewer who must inspect the diff without touching an account.
  EOT
  type        = list(string)
  default     = []
}

variable "offline_plan" {
  description = <<-EOT
    Validation mode: skip the provider's STS credential check so `terraform plan` can run
    with no AWS account (CI, reviewers). Combine with AVAILABILITY_ZONES so no data source
    is read either. Never use it for an apply.
  EOT
  type        = bool
  default     = false
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default = {
    Project   = "transitionproof"
    ManagedBy = "terraform"
  }
}
