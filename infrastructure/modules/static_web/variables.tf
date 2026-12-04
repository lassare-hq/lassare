variable "bucket_name" {
  description = "Name of the S3 bucket for static content"
  type        = string
}

variable "domain_name" {
  description = "Custom domain name for CloudFront distribution"
  type        = string
}

variable "acm_certificate_arn" {
  description = "ARN of ACM certificate for custom domain (must be in us-east-1)"
  type        = string
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
}

variable "distribution_comment" {
  description = "Comment for CloudFront distribution"
  type        = string
  default     = "Lassare Web UI Distribution"
}

variable "default_root_object" {
  description = "Default root object for CloudFront"
  type        = string
  default     = "decision.html"
}

variable "price_class" {
  description = "CloudFront price class"
  type        = string
  default     = "PriceClass_100" # US, Canada, Europe
}

variable "enable_versioning" {
  description = "Enable S3 bucket versioning"
  type        = bool
  default     = true
}

variable "cache_min_ttl" {
  description = "Minimum cache TTL in seconds"
  type        = number
  default     = 0
}

variable "cache_default_ttl" {
  description = "Default cache TTL in seconds"
  type        = number
  default     = 300 # 5 minutes
}

variable "cache_max_ttl" {
  description = "Maximum cache TTL in seconds"
  type        = number
  default     = 3600 # 1 hour
}

variable "forward_headers" {
  description = "Headers to forward to origin"
  type        = list(string)
  default     = ["Origin", "Access-Control-Request-Method", "Access-Control-Request-Headers"]
}

variable "tags" {
  description = "Additional tags for resources"
  type        = map(string)
  default     = {}
}
