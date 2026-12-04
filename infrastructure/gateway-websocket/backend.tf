/**
 * Terraform Backend Configuration for Gateway WebSocket
 *
 * Uses shared S3 backend for state storage and DynamoDB for locking.
 * WebSocket API Gateway for real-time agent communication.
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
    key            = "gateway/websocket/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "lassare"
      Component   = "gateway-websocket"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
