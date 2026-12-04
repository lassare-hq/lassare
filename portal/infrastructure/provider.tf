# Terraform Provider Configuration for Lassare Customer Portal

terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Backend configuration for remote state
  # Note: Use -backend-config for different environments, e.g.:
  #   terraform init -backend-config="key=portal/staging/terraform.tfstate"
  backend "s3" {
    bucket         = "lassare-terraform-state"
    key            = "portal/dev/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "Lassare"
      Feature     = "002-customer-portal"
      ManagedBy   = "Terraform"
      Environment = var.environment
    }
  }
}

# Data sources
data "aws_caller_identity" "current" {}
