# Variables for Observability Module

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "Environment must be dev, staging, or prod"
  }
}

variable "aws_region" {
  description = "AWS region for CloudWatch dashboards"
  type        = string
  default     = "us-east-1"
}

variable "alarm_actions_enabled" {
  description = "Enable alarm actions (set to false for testing)"
  type        = bool
  default     = true
}

variable "alert_email" {
  description = "Email address for alarm notifications (optional)"
  type        = string
  default     = ""
}

variable "create_dashboards" {
  description = "Create CloudWatch dashboards (disable to deploy alarms only)"
  type        = bool
  default     = false
}
