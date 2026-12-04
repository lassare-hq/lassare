/**
 * Variables for MCP Lambda Infrastructure
 *
 * MCP Server Lambda providing the `ask` tool only.
 * Uses Lambda Function URL (no API Gateway - see api-gateway.tf for rationale).
 *
 */

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging, or prod."
  }
}

variable "ecr_repository_url" {
  description = "ECR repository URL for the Lambda container image"
  type        = string
}

variable "image_tag" {
  description = "Container image tag to deploy"
  type        = string
  default     = "latest"
}

variable "gateway_ws_url" {
  description = "WebSocket URL of the Gateway (for ask tool)"
  type        = string
}

variable "gateway_api_url" {
  description = "REST API URL of the Gateway (for status checks)"
  type        = string
}

variable "portal_api_url" {
  description = "URL of the Portal API (for API key validation)"
  type        = string
}

variable "portal_table_name" {
  description = "Name of the Portal DynamoDB table (for usage tracking)"
  type        = string
  default     = ""  # If empty, usage tracking is disabled
}

# DEPRECATED: Custom domain variables removed with API Gateway
# Kept for future ALB implementation if custom domain needed
# variable "custom_domain_name" { ... }
# variable "acm_certificate_arn" { ... }
# variable "hosted_zone_id" { ... }

variable "origin_verify_secret" {
  description = "Shared secret for origin verification (Cloudflare Worker → Lambda)"
  type        = string
  sensitive   = true
}

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}
