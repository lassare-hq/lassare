# Observability Module for Lassare Gateway
# CloudWatch dashboards and alarms
#
# Creates:
# - SNS topic for alarm notifications (lassare-alerts)
# - 4 CloudWatch dashboards (API, Business, Notifications, System)
# - 11 CloudWatch alarms for critical metrics

terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

# SNS Topic for Alarm Notifications
resource "aws_sns_topic" "alerts" {
  name              = "lassare-alerts-${var.environment}"
  display_name      = "Lassare Gateway Alerts (${var.environment})"
  kms_master_key_id = "alias/aws/sns"  # Encrypt messages

  tags = {
    Name        = "lassare-alerts-${var.environment}"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

# SNS Topic Policy (allow CloudWatch to publish)
resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowCloudWatchAlarms"
        Effect = "Allow"
        Principal = {
          Service = "cloudwatch.amazonaws.com"
        }
        Action   = "SNS:Publish"
        Resource = aws_sns_topic.alerts.arn
      }
    ]
  })
}

# Email Subscription for Alerts
resource "aws_sns_topic_subscription" "alerts_email" {
  count     = var.alert_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# Outputs
output "sns_topic_arn" {
  description = "ARN of SNS topic for alarm notifications"
  value       = aws_sns_topic.alerts.arn
}

output "sns_topic_name" {
  description = "Name of SNS topic for alarm notifications"
  value       = aws_sns_topic.alerts.name
}
