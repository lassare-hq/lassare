/**
 * DynamoDB Module Variables
 */

variable "table_name" {
  description = "Name of the DynamoDB table"
  type        = string
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
}

variable "billing_mode" {
  description = "Billing mode for DynamoDB (PROVISIONED or PAY_PER_REQUEST)"
  type        = string
  default     = "PAY_PER_REQUEST"

  validation {
    condition     = contains(["PROVISIONED", "PAY_PER_REQUEST"], var.billing_mode)
    error_message = "Billing mode must be either PROVISIONED or PAY_PER_REQUEST"
  }
}

variable "read_capacity" {
  description = "Read capacity units (only used if billing_mode = PROVISIONED)"
  type        = number
  default     = 5
}

variable "write_capacity" {
  description = "Write capacity units (only used if billing_mode = PROVISIONED)"
  type        = number
  default     = 5
}

variable "gsi_read_capacity" {
  description = "GSI read capacity units (only used if billing_mode = PROVISIONED)"
  type        = number
  default     = 5
}

variable "gsi_write_capacity" {
  description = "GSI write capacity units (only used if billing_mode = PROVISIONED)"
  type        = number
  default     = 5
}

variable "enable_point_in_time_recovery" {
  description = "Enable point-in-time recovery for the table"
  type        = bool
  default     = true
}

variable "enable_streams" {
  description = "Enable DynamoDB streams for event-driven processing"
  type        = bool
  default     = false
}

variable "use_kms_encryption" {
  description = "Whether to use KMS encryption (true) or AWS-owned encryption (false). AWS-owned is free and recommended for most use cases."
  type        = bool
  default     = false
}

variable "kms_key_arn" {
  description = "ARN of custom KMS key for server-side encryption. Only used if use_kms_encryption = true. If null, uses AWS-managed key (aws/dynamodb)."
  type        = string
  default     = null
}

variable "create_alarms" {
  description = "Whether to create CloudWatch alarms for the table"
  type        = bool
  default     = true
}

variable "alarm_sns_topic_arn" {
  description = "SNS topic ARN for CloudWatch alarms"
  type        = string
  default     = ""
}

variable "tags" {
  description = "Additional tags for the DynamoDB table"
  type        = map(string)
  default     = {}
}
