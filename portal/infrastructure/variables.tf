# Terraform Variables for Lassare Customer Portal Infrastructure

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging, or prod."
  }
}

variable "aws_region" {
  description = "AWS region for resource deployment"
  type        = string
  default     = "us-east-1"
}

variable "github_repository_url" {
  description = "GitHub repository URL for Amplify deployment"
  type        = string
  default     = "https://github.com/your-org/lassare"
}

variable "portal_api_lambda_memory" {
  description = "Memory allocation for Portal API Lambda (MB)"
  type        = number
  default     = 512
}

variable "portal_api_lambda_timeout" {
  description = "Timeout for Portal API Lambda (seconds)"
  type        = number
  default     = 30
}

variable "cognito_trigger_lambda_memory" {
  description = "Memory allocation for Cognito trigger Lambdas (MB)"
  type        = number
  default     = 256
}

variable "cognito_trigger_lambda_timeout" {
  description = "Timeout for Cognito trigger Lambdas (seconds)"
  type        = number
  default     = 10
}

variable "enable_deletion_protection" {
  description = "Enable deletion protection for critical resources"
  type        = bool
  default     = false
}

variable "cognito_prevent_destroy" {
  description = <<-EOT
    Prevent Terraform from destroying Cognito user pools.
    CRITICAL: Set to true for staging/prod to protect user accounts.
    Only set to false for dev environments that need full teardown capability.
    WARNING: Setting to false and running terraform destroy WILL DELETE ALL USERS.
  EOT
  type        = bool
  default     = true # Safe default - protect users
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 30
}

variable "alarm_email" {
  description = "Email address for alarm and admin notifications"
  type        = string
  default     = ""
}

variable "portal_frontend_url" {
  description = "Portal frontend URL (varies by environment)"
  type        = string
  default     = "https://portal-dev.lassare.com"
}

variable "slack_client_id" {
  description = "Slack app client ID for OAuth (not secret, same across envs)"
  type        = string
  default     = ""
}

# Cloudflare Turnstile (bot protection)
variable "turnstile_site_key" {
  description = "Cloudflare Turnstile site key for signup captcha. Public key, same as marketing site."
  type        = string
  default     = ""
}

#------------------------------------------------------------------------------
# Feature 007: Ask Launch - Amplify Apps
#------------------------------------------------------------------------------

variable "amplify_basic_auth_enabled" {
  description = "Enable basic auth for Amplify dev apps"
  type        = bool
  default     = false
}

variable "amplify_basic_auth_username" {
  description = "Basic auth username for Amplify dev apps"
  type        = string
  default     = ""
  sensitive   = true
}

variable "amplify_basic_auth_password" {
  description = "Basic auth password for Amplify dev apps"
  type        = string
  default     = ""
  sensitive   = true
}

variable "portal_domain" {
  description = "Custom domain for portal Amplify app (e.g., portal-dev.lassare.com). Empty to skip domain setup."
  type        = string
  default     = ""
}

variable "website_ask_domain" {
  description = "Custom domain for website-ask Amplify app (e.g., ask-dev.lassare.com). Empty to skip domain setup."
  type        = string
  default     = ""
}

variable "portal_ask_domain" {
  description = "Custom domain for portal-ask Amplify app (e.g., portal-ask-dev.lassare.com). Empty to skip domain setup."
  type        = string
  default     = ""
}
