locals {
  name = "${var.project_name}-${var.environment}"

  # DNS is managed when there is a hostname AND a zone to put it in. Derived from
  # variables only: a zone created in the same run has an unknown id at plan time, and a
  # `count` may not depend on an unknown value.
  manage_dns = var.domain_name != "" && (var.route53_zone_id != "" || var.create_route53_zone)

  # TLS is on when there is a hostname to certify or a certificate was supplied. Known at
  # plan time even when the certificate itself is created in this run.
  tls_enabled = var.domain_name != "" || var.certificate_arn != ""

  # Image to run: an explicit CONTAINER_IMAGE wins; else the ECR repository created here;
  # else the GHCR reference this template has always deployed, so a plain `terraform plan`
  # keeps working with no variables at all.
  container_image = (
    var.container_image != ""
    ? var.container_image
    : (
      var.create_ecr_repository
      ? "${module.ecr[0].repository_url}:latest"
      : "ghcr.io/divakar-v-cse/transitionproof-backend:latest"
    )
  )

  # Where alarms publish. Your own topic ARN wins over one created here; neither = silent.
  alarm_action_arn = (
    var.alarm_sns_topic_arn != ""
    ? var.alarm_sns_topic_arn
    : (var.create_alarm_topic ? module.alerts[0].topic_arn : "")
  )
}

module "networking" {
  source = "./modules/networking"

  name               = local.name
  vpc_cidr           = var.vpc_cidr
  az_count           = var.az_count
  availability_zones = var.availability_zones
  # One NAT gateway is a deliberate cost/availability trade-off for a portfolio stack.
  # Two NAT gateways double that line item; see the cost section in the Phase 15 guide.
  single_nat = true
}

module "security" {
  source = "./modules/security"

  name                  = local.name
  vpc_id                = module.networking.vpc_id
  allowed_ingress_cidrs = var.allowed_ingress_cidrs
}

# Optional registry. count = 0 keeps this stack exactly as it was before ECR existed.
module "ecr" {
  count = var.create_ecr_repository ? 1 : 0

  source = "./modules/ecr"

  name        = local.name
  kms_key_arn = module.security.kms_key_arn
}

# Optional alarm channel.
module "alerts" {
  count = var.create_alarm_topic ? 1 : 0

  source = "./modules/alerts"

  name        = local.name
  alarm_email = var.alarm_email
}

# Optional TLS: certificate plus (optionally) a hosted zone. With no DOMAIN_NAME this
# module creates nothing and the load balancer stays HTTP-only.
module "edge" {
  source = "./modules/edge"

  name                = local.name
  domain_name         = var.domain_name
  certificate_arn     = var.certificate_arn
  route53_zone_id     = var.route53_zone_id
  create_route53_zone = var.create_route53_zone
  route53_zone_name   = var.route53_zone_name
}

module "storage" {
  source = "./modules/storage"

  name        = local.name
  kms_key_arn = module.security.kms_key_arn
}

module "database" {
  source = "./modules/database"

  name               = local.name
  private_subnet_ids = module.networking.private_subnet_ids
  security_group_id  = module.security.rds_security_group_id
  instance_class     = var.db_instance_class
  db_name            = var.db_name
  db_username        = var.db_username
  kms_key_arn        = module.security.kms_key_arn
}

# Runtime secrets the API is given by ECS: DATABASE_URL (composed from the RDS endpoint and
# the generated password) and SECRET_KEY (generated here). One secret, one KMS key, one ARN
# to grant - and neither value is ever written into the task definition in plain text.
module "app_secrets" {
  source = "./modules/app_secrets"

  name         = local.name
  kms_key_arn  = module.security.kms_key_arn
  database_url = module.database.database_url
}

module "compute" {
  source = "./modules/compute"

  name                = local.name
  region              = var.aws_region
  vpc_id              = module.networking.vpc_id
  public_subnet_ids   = module.networking.public_subnet_ids
  private_subnet_ids  = module.networking.private_subnet_ids
  alb_security_group  = module.security.alb_security_group_id
  task_security_group = module.security.ecs_security_group_id
  container_image     = local.container_image
  container_cpu       = var.container_cpu
  container_memory    = var.container_memory
  desired_count       = var.desired_count
  bucket_name         = module.storage.bucket_name
  bucket_arn          = module.storage.bucket_arn
  kms_key_arn         = module.security.kms_key_arn
  app_secret_arn      = module.app_secrets.secret_arn
  log_group_name      = module.monitoring.log_group_name
  certificate_arn     = module.edge.certificate_arn
  tls_enabled         = local.tls_enabled
}

# The record that publishes the load balancer under DOMAIN_NAME. Skipped entirely when
# there is no hostname or no zone.
module "dns" {
  count = local.manage_dns ? 1 : 0

  source = "./modules/dns"

  name         = local.name
  enabled      = local.manage_dns
  zone_id      = module.edge.zone_id
  record_name  = var.domain_name
  alb_dns_name = module.compute.alb_dns_name
  alb_zone_id  = module.compute.alb_zone_id
}

module "monitoring" {
  source = "./modules/monitoring"

  name             = local.name
  region           = var.aws_region
  cluster_name     = module.compute.cluster_name
  service_name     = module.compute.service_name
  alb_arn_suffix   = module.compute.alb_arn_suffix
  db_instance_id   = module.database.instance_id
  alarm_action_arn = local.alarm_action_arn
}
