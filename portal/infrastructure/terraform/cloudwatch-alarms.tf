# CloudWatch Alarms for Portal Monitoring
#
# CloudWatch alarms for critical metrics.
#
# Monitors:
# - Lambda errors and throttles
# - DynamoDB throttling
# - API Gateway 5xx errors
# - Circuit breaker events

locals {
  alarm_namespace = "LassarePortal/${var.environment}"
  sns_topic_arn   = aws_sns_topic.portal_alerts.arn
}

# ============================================================================
# SNS Topic for Alarm Notifications
# ============================================================================

resource "aws_sns_topic" "portal_alerts" {
  name = "lassare-portal-${var.environment}-alerts"

  tags = {
    Name        = "lassare-portal-${var.environment}-alerts"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "terraform"
  }
}

resource "aws_sns_topic_subscription" "portal_alerts_email" {
  count     = var.alarm_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.portal_alerts.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

# ============================================================================
# Lambda Function Alarms
# ============================================================================

resource "aws_cloudwatch_metric_alarm" "portal_api_errors" {
  alarm_name          = "lassare-portal-api-${var.environment}-errors"
  alarm_description   = "Portal API Lambda errors exceed threshold"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 60 # 1 minute
  statistic           = "Sum"
  threshold           = 10 # Alert if >10 errors in 2 minutes
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = "lassare-portal-api-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]
  ok_actions    = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-api-${var.environment}-errors"
    Environment = var.environment
    Severity    = "high"
  }
}

resource "aws_cloudwatch_metric_alarm" "portal_api_throttles" {
  alarm_name          = "lassare-portal-api-${var.environment}-throttles"
  alarm_description   = "Portal API Lambda throttling detected"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Throttles"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 5 # Alert if >5 throttles in 1 minute
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = "lassare-portal-api-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-api-${var.environment}-throttles"
    Environment = var.environment
    Severity    = "critical"
  }
}

resource "aws_cloudwatch_metric_alarm" "portal_api_duration" {
  alarm_name          = "lassare-portal-api-${var.environment}-duration"
  alarm_description   = "Portal API Lambda duration exceeds 5 seconds"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Average"
  threshold           = 5000 # 5 seconds in milliseconds
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = "lassare-portal-api-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-api-${var.environment}-duration"
    Environment = var.environment
    Severity    = "medium"
  }
}

# ============================================================================
# DynamoDB Alarms
# ============================================================================

resource "aws_cloudwatch_metric_alarm" "dynamodb_read_throttles" {
  alarm_name          = "lassare-portal-${var.environment}-dynamodb-read-throttles"
  alarm_description   = "DynamoDB read throttling detected"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "ReadThrottleEvents"
  namespace           = "AWS/DynamoDB"
  period              = 60
  statistic           = "Sum"
  threshold           = 10 # Alert if >10 throttles in 2 minutes
  treat_missing_data  = "notBreaching"

  dimensions = {
    TableName = "lassare-portal-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-${var.environment}-read-throttles"
    Environment = var.environment
    Severity    = "high"
  }
}

resource "aws_cloudwatch_metric_alarm" "dynamodb_write_throttles" {
  alarm_name          = "lassare-portal-${var.environment}-dynamodb-write-throttles"
  alarm_description   = "DynamoDB write throttling detected"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "WriteThrottleEvents"
  namespace           = "AWS/DynamoDB"
  period              = 60
  statistic           = "Sum"
  threshold           = 10
  treat_missing_data  = "notBreaching"

  dimensions = {
    TableName = "lassare-portal-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-${var.environment}-write-throttles"
    Environment = var.environment
    Severity    = "high"
  }
}

# ============================================================================
# API Gateway Alarms
# ============================================================================

resource "aws_cloudwatch_metric_alarm" "api_gateway_5xx_errors" {
  alarm_name          = "lassare-portal-api-${var.environment}-5xx-errors"
  alarm_description   = "API Gateway 5xx errors exceed threshold"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "5XXError"
  namespace           = "AWS/ApiGateway"
  period              = 60
  statistic           = "Sum"
  threshold           = 20 # Alert if >20 5xx errors in 2 minutes
  treat_missing_data  = "notBreaching"

  dimensions = {
    ApiName = "lassare-portal-api-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-api-${var.environment}-5xx"
    Environment = var.environment
    Severity    = "high"
  }
}

resource "aws_cloudwatch_metric_alarm" "api_gateway_latency" {
  alarm_name          = "lassare-portal-api-${var.environment}-latency"
  alarm_description   = "API Gateway latency exceeds 3 seconds"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "Latency"
  namespace           = "AWS/ApiGateway"
  period              = 60
  statistic           = "Average"
  threshold           = 3000 # 3 seconds in milliseconds
  treat_missing_data  = "notBreaching"

  dimensions = {
    ApiName = "lassare-portal-api-${var.environment}"
  }

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-api-${var.environment}-latency"
    Environment = var.environment
    Severity    = "medium"
  }
}

# ============================================================================
# Custom Business Metrics Alarms
# ============================================================================

resource "aws_cloudwatch_metric_alarm" "circuit_breaker_open" {
  alarm_name          = "lassare-portal-${var.environment}-circuit-breaker-open"
  alarm_description   = "Multiple webhook circuit breakers open"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "CircuitBreakerOpen"
  namespace           = local.alarm_namespace
  period              = 300
  statistic           = "Sum"
  threshold           = 10 # Alert if >10 circuit breakers open in 5 minutes
  treat_missing_data  = "notBreaching"

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-${var.environment}-circuit-breakers"
    Environment = var.environment
    Severity    = "low"
  }
}

resource "aws_cloudwatch_metric_alarm" "webhook_delivery_failures" {
  alarm_name          = "lassare-portal-${var.environment}-webhook-failures"
  alarm_description   = "High webhook delivery failure rate"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "WebhookDeliveryFailure"
  namespace           = local.alarm_namespace
  period              = 300
  statistic           = "Sum"
  threshold           = 100 # Alert if >100 failures in 10 minutes
  treat_missing_data  = "notBreaching"

  alarm_actions = [local.sns_topic_arn]

  tags = {
    Name        = "lassare-portal-${var.environment}-webhook-failures"
    Environment = var.environment
    Severity    = "medium"
  }
}

# ============================================================================
# Composite Alarms (Multiple conditions)
# ============================================================================

resource "aws_cloudwatch_composite_alarm" "portal_critical_health" {
  alarm_name        = "lassare-portal-${var.environment}-critical-health"
  alarm_description = "Multiple critical issues detected in Portal"
  actions_enabled   = true
  alarm_actions     = [local.sns_topic_arn]
  ok_actions        = [local.sns_topic_arn]

  alarm_rule = join(" OR ", [
    "ALARM(${aws_cloudwatch_metric_alarm.portal_api_throttles.alarm_name})",
    "ALARM(${aws_cloudwatch_metric_alarm.dynamodb_read_throttles.alarm_name})",
    "ALARM(${aws_cloudwatch_metric_alarm.dynamodb_write_throttles.alarm_name})",
    "ALARM(${aws_cloudwatch_metric_alarm.api_gateway_5xx_errors.alarm_name})",
  ])

  tags = {
    Name        = "lassare-portal-${var.environment}-critical"
    Environment = var.environment
    Severity    = "critical"
  }
}

# ============================================================================
# Variables
# ============================================================================

variable "alarm_email" {
  description = "Email address for alarm notifications"
  type        = string
  default     = ""
}

variable "environment" {
  description = "Environment name (dev, staging, prod)"
  type        = string
  default     = "dev"
}

# ============================================================================
# Outputs
# ============================================================================

output "sns_topic_arn" {
  description = "ARN of SNS topic for alarm notifications"
  value       = aws_sns_topic.portal_alerts.arn
}

# ============================================================================
# SNS Topic for Admin Notifications (signups)
# ============================================================================

resource "aws_sns_topic" "admin_notifications" {
  name = "lassare-admin-notifications-${var.environment}"

  tags = {
    Name        = "lassare-admin-notifications-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "terraform"
  }
}

resource "aws_sns_topic_subscription" "admin_notifications_email" {
  count     = var.alarm_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.admin_notifications.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

output "admin_notifications_topic_arn" {
  description = "ARN of SNS topic for admin notifications (signups)"
  value       = aws_sns_topic.admin_notifications.arn
}

output "alarm_names" {
  description = "Names of all configured alarms"
  value = [
    aws_cloudwatch_metric_alarm.portal_api_errors.alarm_name,
    aws_cloudwatch_metric_alarm.portal_api_throttles.alarm_name,
    aws_cloudwatch_metric_alarm.portal_api_duration.alarm_name,
    aws_cloudwatch_metric_alarm.dynamodb_read_throttles.alarm_name,
    aws_cloudwatch_metric_alarm.dynamodb_write_throttles.alarm_name,
    aws_cloudwatch_metric_alarm.api_gateway_5xx_errors.alarm_name,
    aws_cloudwatch_metric_alarm.api_gateway_latency.alarm_name,
    aws_cloudwatch_metric_alarm.circuit_breaker_open.alarm_name,
    aws_cloudwatch_metric_alarm.webhook_delivery_failures.alarm_name,
  ]
}
