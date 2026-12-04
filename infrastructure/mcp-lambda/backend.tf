/**
 * Terraform Backend Configuration for MCP Lambda
 *
 * Uses shared S3 backend for state storage and DynamoDB for locking.
 */

terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  backend "s3" {
    bucket         = "lassare-terraform-state"
    key            = "mcp-service/mcp-lambda/terraform.tfstate"  # Overridden per-env via -backend-config in CI
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}

provider "aws" {
  region = "us-east-1"

  default_tags {
    tags = {
      Project   = "lassare"
      Component = "mcp-lambda"
      ManagedBy = "terraform"
    }
  }
}
