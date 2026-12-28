terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # REMOTE STATE IS OPTIONAL AND NEVER HARD-CODED HERE.
  #
  # A `backend "s3"` block with literal values would force every user of this template to
  # own a bucket in the author's account. Instead, copy `backend.tf.example` to
  # `backend.tf` and fill in your own bucket, key, region and lock table, then run:
  #
  #     terraform init -migrate-state
  #
  # Local state (the default) is fine for a first apply and for `terraform plan`; remote
  # state is what a team needs, because it locks the state file while one person applies.
  # No bucket, table or credential is created by this configuration.
}
