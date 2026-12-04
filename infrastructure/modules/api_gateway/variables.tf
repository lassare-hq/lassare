/**
 * API Gateway Module Variables
 */

variable "api_name" {
  description = "Name of the REST API"
  type        = string
}

variable "api_description" {
  description = "Description of the REST API"
  type        = string
  default     = ""
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
}

variable "stage_name" {
  description = "Stage name for the API deployment (environment: dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "endpoint_type" {
  description = "Endpoint type (REGIONAL, EDGE, or PRIVATE)"
  type        = string
  default     = "REGIONAL"
}

variable "lambda_function_name" {
  description = "Name of the Lambda function to integrate"
  type        = string
}

variable "lambda_invoke_arn" {
  description = "Invoke ARN of the Lambda function"
  type        = string
}

variable "integration_timeout_ms" {
  description = "Integration timeout in milliseconds"
  type        = number
  default     = 29000 # Maximum for Lambda
}

variable "binary_media_types" {
  description = "Binary media types supported by the API"
  type        = list(string)
  default     = ["application/octet-stream", "multipart/form-data"]
}

variable "minimum_compression_size" {
  description = "Minimum response size to compress (bytes, -1 to disable)"
  type        = number
  default     = 1024
}

# Logging
variable "logging_level" {
  description = "Logging level (OFF, ERROR, INFO)"
  type        = string
  default     = "INFO"
}

variable "data_trace_enabled" {
  description = "Enable data trace logging"
  type        = bool
  default     = false
}

variable "metrics_enabled" {
  description = "Enable CloudWatch metrics"
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 14
}

variable "log_kms_key_arn" {
  description = "KMS key ARN for encrypting CloudWatch logs"
  type        = string
  default     = null
}

variable "enable_xray_tracing" {
  description = "Enable X-Ray tracing"
  type        = bool
  default     = false
}

# Throttling
variable "throttling_burst_limit" {
  description = "Throttling burst limit (requests)"
  type        = number
  default     = 5000
}

variable "throttling_rate_limit" {
  description = "Throttling rate limit (requests per second)"
  type        = number
  default     = 10000
}

# Caching
variable "caching_enabled" {
  description = "Enable API Gateway caching"
  type        = bool
  default     = false
}

variable "cache_ttl_seconds" {
  description = "Cache TTL in seconds"
  type        = number
  default     = 300
}

# Custom Domain
variable "custom_domain_name" {
  description = "Custom domain name for the API"
  type        = string
  default     = null
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN for custom domain"
  type        = string
  default     = null
}

variable "base_path" {
  description = "Base path for custom domain mapping"
  type        = string
  default     = ""
}

# WAF
variable "waf_web_acl_arn" {
  description = "WAF Web ACL ARN to associate with the API"
  type        = string
  default     = null
}

# Alarms
variable "create_alarms" {
  description = "Create CloudWatch alarms for the API"
  type        = bool
  default     = true
}

variable "alarm_sns_topic_arn" {
  description = "SNS topic ARN for CloudWatch alarms"
  type        = string
  default     = ""
}

variable "error_4xx_threshold" {
  description = "Threshold for 4xx error alarm"
  type        = number
  default     = 50
}

variable "error_5xx_threshold" {
  description = "Threshold for 5xx error alarm"
  type        = number
  default     = 10
}

variable "latency_threshold_ms" {
  description = "Threshold for latency alarm (milliseconds)"
  type        = number
  default     = 1000
}

variable "tags" {
  description = "Additional tags for resources"
  type        = map(string)
  default     = {}
}
