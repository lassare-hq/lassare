/**
 * SQS Queue Module Variables
 */

variable "queue_name" {
  description = "Name of the SQS queue"
  type        = string
}

variable "environment" {
  description = "Environment name (dev, staging, production)"
  type        = string
}

variable "visibility_timeout" {
  description = "Visibility timeout in seconds (should match Lambda timeout + buffer)"
  type        = number
  default     = 60
}

variable "message_retention" {
  description = "Message retention period in seconds (4 days default)"
  type        = number
  default     = 345600 # 4 days
}

variable "max_message_size" {
  description = "Maximum message size in bytes"
  type        = number
  default     = 262144 # 256 KB
}

variable "delay_seconds" {
  description = "Delay before message becomes visible"
  type        = number
  default     = 0
}

variable "receive_wait_time" {
  description = "Long polling wait time in seconds"
  type        = number
  default     = 20
}

variable "max_receive_count" {
  description = "Max receives before sending to DLQ"
  type        = number
  default     = 3
}

variable "dlq_message_retention" {
  description = "DLQ message retention in seconds (14 days default)"
  type        = number
  default     = 1209600 # 14 days
}

variable "kms_key_id" {
  description = "KMS key ID for encryption (omit for default AWS managed key)"
  type        = string
  default     = null
}

variable "create_alarms" {
  description = "Whether to create CloudWatch alarms"
  type        = bool
  default     = true
}

variable "dlq_alarm_threshold" {
  description = "DLQ message count alarm threshold"
  type        = number
  default     = 1
}

variable "message_age_alarm_threshold" {
  description = "Message age alarm threshold in seconds"
  type        = number
  default     = 300 # 5 minutes
}

variable "alarm_sns_topic_arn" {
  description = "SNS topic ARN for alarm notifications"
  type        = string
  default     = ""
}

variable "tags" {
  description = "Additional tags for resources"
  type        = map(string)
  default     = {}
}
