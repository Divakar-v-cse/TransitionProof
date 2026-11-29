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

  # Remote state is prepared but deliberately commented out: enabling it requires a
  # bucket that already exists. See docs/PHASE-15-GUIDE.md before uncommenting.
  # backend "s3" {
  #   bucket         = "REPLACE-with-your-state-bucket"
  #   key            = "transitionproof/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "transitionproof-tf-lock"
  #   encrypt        = true
  # }
}
