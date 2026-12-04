/**
 * DynamoDB Table Module
 *
 * Implements single-table design for Lassare Gateway with:
 * - GSI1 for project/company/user relationships
 * - GSI2 for timeout monitoring (CRITICAL for TimeoutService)
 * - GSI3 for company-level queries
 * - GSI4 for delivery record queries
 * - GSI5 for WebSocket connection management
 * - GSI6 for company-level audit queries (replaces table scan)
 * - KMS encryption at rest
 * - Point-in-time recovery
 * - On-demand billing mode
 *
 */

terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# DynamoDB Table - Single Table Design
resource "aws_dynamodb_table" "main" {
  name         = var.table_name
  billing_mode = var.billing_mode
  hash_key     = "PK"
  range_key    = "SK"

  # Read/Write capacity (only used if billing_mode = PROVISIONED)
  read_capacity  = var.billing_mode == "PROVISIONED" ? var.read_capacity : null
  write_capacity = var.billing_mode == "PROVISIONED" ? var.write_capacity : null

  # Primary Key Attributes
  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  # GSI1 Attributes - For project/company/user queries
  attribute {
    name = "GSI1PK"
    type = "S"
  }

  attribute {
    name = "GSI1SK"
    type = "S"
  }

  # GSI2 Attributes - For timeout monitoring (CRITICAL)
  attribute {
    name = "GSI2PK"
    type = "S"
  }

  attribute {
    name = "GSI2SK"
    type = "S"
  }

  # GSI3 Attributes - For company-level queries (requests list)
  attribute {
    name = "GSI3PK"
    type = "S"
  }

  attribute {
    name = "GSI3SK"
    type = "S"
  }

  # GSI4 Attributes - For delivery record queries by channel/recipient
  attribute {
    name = "GSI4PK"
    type = "S"
  }

  attribute {
    name = "GSI4SK"
    type = "S"
  }

  # GSI5 Attributes - For WebSocket connection management
  attribute {
    name = "GSI5PK"
    type = "S"
  }

  attribute {
    name = "GSI5SK"
    type = "S"
  }

  # GSI6 Attributes - For company-level audit queries (replaces table scan)
  attribute {
    name = "GSI6PK"
    type = "S"
  }

  attribute {
    name = "GSI6SK"
    type = "S"
  }

  # GSI1 - Project/Company/User Relationships
  # Used for:
  # - Get all requests for a project
  # - Get all approvers for a user
  # - Get all Slack workspaces for a company
  # - Get all webhooks for a company
  global_secondary_index {
    name            = "GSI1"
    hash_key        = "GSI1PK"
    range_key       = "GSI1SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI2 - Timeout Monitoring (CRITICAL for TimeoutService)
  # Used for:
  # - Find pending requests needing reminder/escalation/expiry
  # - Query: GSI2PK = "STATUS#pending" AND GSI2SK < "EXPIRES#{current_timestamp}"
  global_secondary_index {
    name            = "GSI2"
    hash_key        = "GSI2PK"
    range_key       = "GSI2SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI3 - Company-level Queries
  # Used for:
  # - List all requests for a company (Requests page in Portal)
  # - Query: GSI3PK = "COMPANY#{company_id}" AND GSI3SK between timestamps
  global_secondary_index {
    name            = "GSI3"
    hash_key        = "GSI3PK"
    range_key       = "GSI3SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI4 - Delivery Record Queries by Channel/Recipient
  # Used for:
  # - List all webhook deliveries for a specific webhook (Webhook delivery log in Portal)
  # - Query: GSI4PK = "DELIVERY#webhook#{webhook_id}" AND GSI4SK (timestamp)
  global_secondary_index {
    name            = "GSI4"
    hash_key        = "GSI4PK"
    range_key       = "GSI4SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI5 - WebSocket Connection Management
  # Used for:
  # - Find active connection by connection_id
  # - Query all pending requests for a connection (on reconnect)
  # - Query: GSI5PK = "CONN#{connection_id}" AND GSI5SK = request_id
  # - Cleanup on disconnect
  global_secondary_index {
    name            = "GSI5"
    hash_key        = "GSI5PK"
    range_key       = "GSI5SK"
    projection_type = "KEYS_ONLY" # Only need PK/SK to lookup full item

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI6 - Company-level Audit Queries (replaces expensive table scan)
  # Used for:
  # - List all audit entries for a company (Admin Activity Log, Portal Audit)
  # - Query: GSI6PK = "COMPANY#{company_id}#AUDIT" AND GSI6SK between timestamps
  global_secondary_index {
    name            = "GSI6"
    hash_key        = "GSI6PK"
    range_key       = "GSI6SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # GSI7 Attributes - For company-level approval request queries (excludes ask)
  attribute {
    name = "GSI7PK"
    type = "S"
  }

  attribute {
    name = "GSI7SK"
    type = "S"
  }

  # GSI7 - Company-level Approval Requests Only
  # Used for:
  # - Portal Requests page (approval requests only, no ask questions)
  # - Query: GSI7PK = "COMPANY#{company_id}" AND GSI7SK between timestamps
  # - Only populated for req_ items (ask_ items have no GSI7 keys → not indexed)
  global_secondary_index {
    name            = "GSI7"
    hash_key        = "GSI7PK"
    range_key       = "GSI7SK"
    projection_type = "ALL"

    # Capacity (only for PROVISIONED mode)
    read_capacity  = var.billing_mode == "PROVISIONED" ? var.gsi_read_capacity : null
    write_capacity = var.billing_mode == "PROVISIONED" ? var.gsi_write_capacity : null
  }

  # TTL Configuration
  # Used for:
  # - WebhookCircuitState: 24-hour auto-reset
  # - RateLimitCounter: 1-minute auto-expiry
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  # Point-in-Time Recovery
  point_in_time_recovery {
    enabled = var.enable_point_in_time_recovery
  }

  # Server-Side Encryption
  # When use_kms_encryption = false (default), uses AWS-owned encryption (free, no KMS calls)
  # When use_kms_encryption = true, uses AWS-managed KMS key (aws/dynamodb) or custom CMK
  #
  # IMPORTANT: AWS-managed KMS keys incur costs per API call (~$0.03/10k requests)
  # For most use cases, AWS-owned encryption provides equivalent security at no cost
  dynamic "server_side_encryption" {
    for_each = var.use_kms_encryption ? [1] : []
    content {
      enabled     = true
      kms_key_arn = var.kms_key_arn
    }
  }

  # Stream Configuration (optional - for event-driven processing)
  stream_enabled   = var.enable_streams
  stream_view_type = var.enable_streams ? "NEW_AND_OLD_IMAGES" : null

  # Tags
  tags = merge(
    var.tags,
    {
      Name        = var.table_name
      Environment = var.environment
      Service     = "lassare-gateway"
      ManagedBy   = "terraform"
    }
  )

  # Lifecycle
  lifecycle {
    prevent_destroy = true # Protect production data
  }
}

# CloudWatch Alarms for DynamoDB
resource "aws_cloudwatch_metric_alarm" "read_throttle" {
  count = var.create_alarms ? 1 : 0

  alarm_name          = "${var.table_name}-read-throttle"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "2"
  metric_name         = "ReadThrottleEvents"
  namespace           = "AWS/DynamoDB"
  period              = "300"
  statistic           = "Sum"
  threshold           = "10"
  alarm_description   = "DynamoDB read throttle events exceeded threshold"
  alarm_actions       = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  dimensions = {
    TableName = aws_dynamodb_table.main.name
  }

  tags = var.tags
}

resource "aws_cloudwatch_metric_alarm" "write_throttle" {
  count = var.create_alarms ? 1 : 0

  alarm_name          = "${var.table_name}-write-throttle"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "2"
  metric_name         = "WriteThrottleEvents"
  namespace           = "AWS/DynamoDB"
  period              = "300"
  statistic           = "Sum"
  threshold           = "10"
  alarm_description   = "DynamoDB write throttle events exceeded threshold"
  alarm_actions       = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  dimensions = {
    TableName = aws_dynamodb_table.main.name
  }

  tags = var.tags
}

# Outputs
output "table_name" {
  description = "Name of the DynamoDB table"
  value       = aws_dynamodb_table.main.name
}

output "table_arn" {
  description = "ARN of the DynamoDB table"
  value       = aws_dynamodb_table.main.arn
}

output "table_id" {
  description = "ID of the DynamoDB table"
  value       = aws_dynamodb_table.main.id
}

output "stream_arn" {
  description = "ARN of the DynamoDB stream"
  value       = var.enable_streams ? aws_dynamodb_table.main.stream_arn : null
}

output "stream_label" {
  description = "Timestamp of the DynamoDB stream"
  value       = var.enable_streams ? aws_dynamodb_table.main.stream_label : null
}
