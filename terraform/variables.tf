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
  description = "Backend image reference. Built locally or in CI, never invented here."
  type        = string
  default     = "ghcr.io/divakar-v-cse/transitionproof-backend:latest"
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

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default = {
    Project   = "transitionproof"
    ManagedBy = "terraform"
  }
}
