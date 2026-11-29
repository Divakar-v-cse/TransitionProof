locals {
  name = "${var.project_name}-${var.environment}"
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

module "compute" {
  source = "./modules/compute"

  name                = local.name
  region              = var.aws_region
  vpc_id              = module.networking.vpc_id
  public_subnet_ids   = module.networking.public_subnet_ids
  private_subnet_ids  = module.networking.private_subnet_ids
  alb_security_group  = module.security.alb_security_group_id
  task_security_group = module.security.ecs_security_group_id
  container_image     = var.container_image
  container_cpu       = var.container_cpu
  container_memory    = var.container_memory
  desired_count       = var.desired_count
  bucket_name         = module.storage.bucket_name
  bucket_arn          = module.storage.bucket_arn
  kms_key_arn         = module.security.kms_key_arn
  database_secret_arn = module.database.secret_arn
  log_group_name      = module.monitoring.log_group_name
}

module "monitoring" {
  source = "./modules/monitoring"

  name             = local.name
  region           = var.aws_region
  cluster_name     = module.compute.cluster_name
  service_name     = module.compute.service_name
  alb_arn_suffix   = module.compute.alb_arn_suffix
  db_instance_id   = module.database.instance_id
  alarm_action_arn = ""
}
