# SQS Dead-Letter Queue for Failed Webhook Deliveries
# Shared infrastructure for webhook circuit breaker
# Note: Webhooks are delivered by Gateway (Feature 001), but DLQ is provisioned here as foundational infrastructure

resource "aws_sqs_queue" "webhook_dlq" {
  name                       = "webhook-dlq-${var.environment}.fifo"
  fifo_queue                 = true
  content_based_deduplication = true  # Required for FIFO DLQ
  message_retention_seconds  = 1209600 # 14 days retention (allows time for manual review and replay)
  visibility_timeout_seconds = 30      # 30 seconds (prevents duplicate processing during replay)

  # Server-side encryption at rest
  sqs_managed_sse_enabled = true

  # Tags for cost tracking and organization
  tags = {
    Name        = "webhook-dlq-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
    Purpose     = "Dead-letter queue for failed webhook deliveries - FIFO"
  }
}

# CloudWatch alarm for DLQ depth monitoring
resource "aws_cloudwatch_metric_alarm" "webhook_dlq_depth" {
  alarm_name          = "webhook-dlq-depth-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300 # 5 minutes
  statistic           = "Average"
  threshold           = 100 # Alert if more than 100 messages in DLQ
  alarm_description   = "Alert when webhook DLQ has more than 100 failed messages"
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.webhook_dlq.name
  }

  tags = {
    Name        = "webhook-dlq-depth-alarm-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# IAM policy for Gateway Lambda to send messages to DLQ
resource "aws_iam_policy" "webhook_dlq_send" {
  name        = "lassare-webhook-dlq-send-${var.environment}"
  description = "Allow Gateway Lambda to send failed webhook events to DLQ"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "sqs:SendMessage",
          "sqs:GetQueueUrl"
        ]
        Resource = aws_sqs_queue.webhook_dlq.arn
      }
    ]
  })

  tags = {
    Name        = "webhook-dlq-send-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# IAM policy for Portal admin UI to read/replay DLQ messages
resource "aws_iam_policy" "webhook_dlq_admin" {
  name        = "lassare-webhook-dlq-admin-${var.environment}"
  description = "Allow Portal admin to read and replay DLQ messages"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "sqs:ReceiveMessage",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
          "sqs:GetQueueUrl",
          "sqs:PurgeQueue"
        ]
        Resource = aws_sqs_queue.webhook_dlq.arn
      }
    ]
  })

  tags = {
    Name        = "webhook-dlq-admin-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# ============================================================================
# Webhook Delivery Queue
# FIFO queue for reliable webhook delivery with at-least-once guarantee
# ============================================================================

resource "aws_sqs_queue" "webhook_delivery_fifo" {
  name                        = "lassare-webhook-delivery-${var.environment}.fifo"
  fifo_queue                  = true
  content_based_deduplication = true  # Automatic deduplication within 5-minute window
  deduplication_scope         = "messageGroup"  # Dedup per webhook (MessageGroupId)
  fifo_throughput_limit       = "perMessageGroupId"  # High throughput per webhook

  # Message retention: 4 days (96 hours)
  message_retention_seconds = 345600

  # Visibility timeout: 5 minutes (matches Lambda timeout)
  visibility_timeout_seconds = 300

  # Receive wait time for long polling (reduces empty receives)
  receive_wait_time_seconds = 20

  # Dead-letter queue configuration
  # Move to DLQ after 3 receive attempts (3 retries)
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.webhook_dlq.arn
    maxReceiveCount     = 3  # After 3 failed attempts, move to DLQ
  })

  # Server-side encryption at rest
  sqs_managed_sse_enabled = true

  tags = {
    Name        = "webhook-delivery-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
    Purpose     = "FIFO queue for webhook delivery with at-least-once delivery"
  }
}

# CloudWatch alarm for delivery queue age
resource "aws_cloudwatch_metric_alarm" "webhook_delivery_age" {
  alarm_name          = "webhook-delivery-age-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "ApproximateAgeOfOldestMessage"
  namespace           = "AWS/SQS"
  period              = 300 # 5 minutes
  statistic           = "Maximum"
  threshold           = 3600 # Alert if oldest message > 1 hour
  alarm_description   = "Alert when webhook delivery queue has messages older than 1 hour"
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = aws_sqs_queue.webhook_delivery_fifo.name
  }

  tags = {
    Name        = "webhook-delivery-age-alarm-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# IAM policy for Portal Lambda to send messages to delivery queue
resource "aws_iam_policy" "webhook_delivery_send" {
  name        = "lassare-webhook-delivery-send-${var.environment}"
  description = "Allow Portal Lambda to queue webhook deliveries"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "sqs:SendMessage",
          "sqs:GetQueueUrl"
        ]
        Resource = aws_sqs_queue.webhook_delivery_fifo.arn
      }
    ]
  })

  tags = {
    Name        = "webhook-delivery-send-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# IAM policy for Webhook Worker Lambda to consume delivery queue
resource "aws_iam_policy" "webhook_delivery_consume" {
  name        = "lassare-webhook-delivery-consume-${var.environment}"
  description = "Allow Webhook Worker Lambda to consume delivery queue"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "sqs:ReceiveMessage",
          "sqs:DeleteMessage",
          "sqs:GetQueueAttributes",
          "sqs:ChangeMessageVisibility"
        ]
        Resource = aws_sqs_queue.webhook_delivery_fifo.arn
      },
      {
        # Allow worker to send to DLQ if needed
        Effect = "Allow"
        Action = [
          "sqs:SendMessage"
        ]
        Resource = aws_sqs_queue.webhook_dlq.arn
      }
    ]
  })

  tags = {
    Name        = "webhook-delivery-consume-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Outputs
output "webhook_dlq_url" {
  description = "SQS Dead-Letter Queue URL for failed webhook deliveries"
  value       = aws_sqs_queue.webhook_dlq.url
}

output "webhook_dlq_arn" {
  description = "SQS Dead-Letter Queue ARN"
  value       = aws_sqs_queue.webhook_dlq.arn
}

output "webhook_dlq_send_policy_arn" {
  description = "IAM policy ARN for sending messages to DLQ"
  value       = aws_iam_policy.webhook_dlq_send.arn
}

output "webhook_dlq_admin_policy_arn" {
  description = "IAM policy ARN for DLQ admin operations"
  value       = aws_iam_policy.webhook_dlq_admin.arn
}

output "webhook_delivery_queue_url" {
  description = "SQS FIFO Queue URL for webhook delivery"
  value       = aws_sqs_queue.webhook_delivery_fifo.url
}

output "webhook_delivery_queue_arn" {
  description = "SQS FIFO Queue ARN for webhook delivery"
  value       = aws_sqs_queue.webhook_delivery_fifo.arn
}

output "webhook_delivery_send_policy_arn" {
  description = "IAM policy ARN for sending messages to delivery queue"
  value       = aws_iam_policy.webhook_delivery_send.arn
}

output "webhook_delivery_consume_policy_arn" {
  description = "IAM policy ARN for consuming delivery queue"
  value       = aws_iam_policy.webhook_delivery_consume.arn
}
