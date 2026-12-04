/**
 * SES Module Variables
 */

variable "name_prefix" {
  description = "Prefix for resource names"
  type        = string
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
}

variable "metrics_namespace" {
  description = "CloudWatch metrics namespace for SES metrics"
  type        = string
  default     = "Lassare/Email"
}

variable "create_alarms" {
  description = "Whether to create CloudWatch alarms"
  type        = bool
  default     = true
}

variable "alarm_sns_topic_arn" {
  description = "SNS topic ARN for alarm notifications"
  type        = string
  default     = ""
}

# Quota Thresholds
variable "quota_warning_threshold" {
  description = "SES quota utilization threshold for warning alarm (percentage)"
  type        = number
  default     = 80
}

variable "quota_critical_threshold" {
  description = "SES quota utilization threshold for critical alarm (percentage)"
  type        = number
  default     = 95
}

# Deliverability Thresholds
variable "enable_deliverability_alarm" {
  description = "Whether to create deliverability rate alarm"
  type        = bool
  default     = true
}

variable "deliverability_threshold" {
  description = "Minimum acceptable deliverability rate (percentage). Target: >99%"
  type        = number
  default     = 99.0
}

# Bounce Rate Thresholds
variable "enable_bounce_alarm" {
  description = "Whether to create bounce rate alarm"
  type        = bool
  default     = true
}

variable "bounce_rate_threshold" {
  description = "Maximum acceptable bounce rate (percentage). AWS recommends keeping below 5%"
  type        = number
  default     = 5.0
}

# Complaint Rate Thresholds
variable "enable_complaint_alarm" {
  description = "Whether to create complaint rate alarm"
  type        = bool
  default     = true
}

variable "complaint_rate_threshold" {
  description = "Maximum acceptable complaint rate (percentage). AWS recommends keeping below 0.1%"
  type        = number
  default     = 0.1
}

variable "tags" {
  description = "Tags to apply to all resources"
  type        = map(string)
  default     = {}
}
