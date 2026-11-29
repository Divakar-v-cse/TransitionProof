provider "aws" {
  region = var.aws_region

  # No access keys anywhere in this repository. Credentials come from the standard
  # provider chain: environment variables, SSO, or an instance/task role.
  default_tags {
    tags = var.tags
  }
}
