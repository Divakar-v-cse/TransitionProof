provider "aws" {
  region = var.aws_region

  # No access keys anywhere in this repository. Credentials come from the standard
  # provider chain: environment variables, SSO, or an instance/task role.
  default_tags {
    tags = var.tags
  }

  # OFFLINE PLAN (validation only)
  # ------------------------------
  # With `offline_plan = true` the provider does not call STS to confirm the caller's
  # identity. That is the only network call a plan of this stack would otherwise make,
  # so with it switched off - and AZS supplied through `availability_zones` - a plan
  # runs with no AWS account at all. CI uses it to check that a change still plans.
  #
  # These four settings are false in every normal run: an apply always validates the
  # account it is about to change. Never apply with offline_plan set - the provider
  # would try to create resources with whatever credentials happen to be configured,
  # unvalidated.
  skip_credentials_validation = var.offline_plan
  skip_requesting_account_id  = var.offline_plan
  skip_metadata_api_check     = var.offline_plan
  skip_region_validation      = var.offline_plan
}
