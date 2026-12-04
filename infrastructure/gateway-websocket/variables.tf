/**
 * Variables for Gateway WebSocket Infrastructure
 *
 * WebSocket API Gateway for real-time agent communication.
 * Provides instant decision delivery (vs REST polling).
 */

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging, or prod."
  }
}

variable "aws_region" {
  description = "AWS region for deployment"
  type        = string
  default     = "us-east-1"
}

variable "dynamodb_table_name" {
  description = "Name of the Gateway DynamoDB table"
  type        = string
}

variable "dynamodb_table_arn" {
  description = "ARN of the Gateway DynamoDB table"
  type        = string
}

variable "portal_table_name" {
  description = "Name of the Portal DynamoDB table for API key validation"
  type        = string
  default     = null
}

variable "portal_table_arn" {
  description = "ARN of the Portal DynamoDB table for API key validation"
  type        = string
  default     = null
}

variable "secrets_manager_prefix" {
  description = "Prefix for Secrets Manager secrets (e.g., lassare/dev)"
  type        = string
}

variable "custom_domain_name" {
  description = "Custom domain name for WebSocket API (e.g., ws.lassare.com, ws-dev.lassare.com)"
  type        = string
  default     = null
}

variable "acm_certificate_arn" {
  description = "ARN of ACM certificate for custom domain"
  type        = string
  default     = null
}

variable "hosted_zone_id" {
  description = "Route53 hosted zone ID for DNS records (lassare.com zone)"
  type        = string
  default     = null
}

variable "lambda_layer_arn" {
  description = "ARN of shared Lambda layer with dependencies (from SAM stack)"
  type        = string
  default     = null
}

variable "deployment_package_path" {
  description = "Path to Lambda deployment package (zip file)"
  type        = string
  default     = "../../dist/gateway-websocket.zip"
}

variable "throttling_rate_limit" {
  description = "API Gateway throttling rate limit (requests per second)"
  type        = number
  default     = 500
}

variable "throttling_burst_limit" {
  description = "API Gateway throttling burst limit"
  type        = number
  default     = 1000
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 7
}

variable "notification_queue_url" {
  description = "URL of the SQS notification queue"
  type        = string
}

variable "internal_secret_arn" {
  description = "ARN of the internal secret for service-to-service auth"
  type        = string
  default     = null
}

variable "token_encryption_key_arn" {
  description = "ARN of the token encryption key for decrypting Slack tokens"
  type        = string
  default     = null
}

variable "portal_api_url" {
  description = "URL of the Portal API (e.g., https://portal-api-dev.lassare.com)"
  type        = string
  default     = null
}

variable "tags" {
  description = "Additional tags to apply to all resources"
  type        = map(string)
  default     = {}
}
