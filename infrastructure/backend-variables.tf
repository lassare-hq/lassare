/**
 * Variables for Terraform Backend Configuration
 */

variable "backend_region" {
  description = "AWS region for Terraform backend resources"
  type        = string
  default     = "us-east-1"
}

variable "state_bucket_name" {
  description = "S3 bucket name for Terraform state (must be globally unique)"
  type        = string
  default     = "lassare-terraform-state"
}

variable "lock_table_name" {
  description = "DynamoDB table name for Terraform state locking"
  type        = string
  default     = "lassare-terraform-locks"
}
