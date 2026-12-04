/**
 * Dev Environment Variables
 */

variable "aws_region" {
  description = "AWS region for resources"
  type        = string
  default     = "us-east-1"
}

variable "api_gateway_url" {
  description = "API Gateway custom domain URL (full URL for API base path)"
  type        = string
  default     = "https://api-dev.lassare.com"
}

variable "app_web_url" {
  description = "Web UI URL for email approval links"
  type        = string
  default     = "https://app-dev.lassare.com"
}

variable "custom_domain_name" {
  description = "Custom domain name for API Gateway (e.g., api-dev.lassare.com)"
  type        = string
  default     = ""
}

variable "acm_certificate_arn" {
  description = "ARN of ACM certificate for custom domain (must be in us-east-1)"
  type        = string
  default     = ""
}

variable "tags" {
  description = "Additional tags for all resources"
  type        = map(string)
  default     = {}
}
