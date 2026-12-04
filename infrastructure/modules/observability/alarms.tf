# CloudWatch Alarms for Lassare Gateway
# CloudWatch alarms for critical metrics
#
# Per T013h requirements:
# - API: p95 latency >target for 2 periods, 5xx error rate >1% for 5 min
# - Business: timeout_rate >10% for 1 hr, escalation_rate >25% for 1 hr
# - Notifications: p95 delivery latency >5000ms for 2 periods, success_rate <99% over 5 min
# - Queues: DLQ depth >0 for 5 min, message age >300s for 5 min

# ============================================================================
# API Performance Alarms
# ============================================================================

# Alarm: API p95 Latency > 500ms for 2 periods
resource "aws_cloudwatch_metric_alarm" "api_latency_p95_high" {
  alarm_name          = "lassare-${var.environment}-api-latency-p95-high"
  alarm_description   = "API p95 latency exceeded 500ms target for 2 consecutive periods"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "api.latency.p95"
  namespace           = "Lassare/API"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 500  # ms
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "performance"
  }
}

# Alarm: 5xx Error Rate > 1% for 5 minutes
resource "aws_cloudwatch_metric_alarm" "api_5xx_error_rate_high" {
  alarm_name          = "lassare-${var.environment}-api-5xx-error-rate-high"
  alarm_description   = "5xx error rate exceeded 1% for 5 minutes"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "api.errors.rate"
  namespace           = "Lassare/API"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 1  # 1%
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "critical"
    Category    = "availability"
  }
}

# ============================================================================
# Business KPI Alarms
# ============================================================================

# Alarm: Timeout Rate > 10% for 1 hour
resource "aws_cloudwatch_metric_alarm" "timeout_rate_high" {
  alarm_name          = "lassare-${var.environment}-timeout-rate-high"
  alarm_description   = "Request timeout rate exceeded 10% for 1 hour"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "requests.timeout_rate"
  namespace           = "Lassare/Business"
  period              = 3600  # 1 hour
  statistic           = "Average"
  threshold           = 10  # 10%
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "business"
  }
}

# Alarm: Escalation Rate > 25% for 1 hour
resource "aws_cloudwatch_metric_alarm" "escalation_rate_high" {
  alarm_name          = "lassare-${var.environment}-escalation-rate-high"
  alarm_description   = "Request escalation rate exceeded 25% for 1 hour"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "requests.escalation_rate"
  namespace           = "Lassare/Business"
  period              = 3600  # 1 hour
  statistic           = "Average"
  threshold           = 25  # 25%
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "critical"
    Category    = "business"
  }
}

# ============================================================================
# Notification Health Alarms
# ============================================================================

# Alarm: Notification Delivery Latency p95 > 5000ms for 2 periods
resource "aws_cloudwatch_metric_alarm" "notification_latency_p95_high" {
  alarm_name          = "lassare-${var.environment}-notification-latency-p95-high"
  alarm_description   = "Notification delivery latency p95 exceeded 5000ms for 2 consecutive periods"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "notification.delivery.latency"
  namespace           = "Lassare/Notifications"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 5000  # ms
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "performance"
  }
}

# Alarm: Notification Success Rate < 99% over 5 minutes
resource "aws_cloudwatch_metric_alarm" "notification_success_rate_low" {
  alarm_name          = "lassare-${var.environment}-notification-success-rate-low"
  alarm_description   = "Notification success rate dropped below 99% for 5 minutes"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 1
  metric_name         = "notification.success_rate"
  namespace           = "Lassare/Notifications"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 99  # 99%
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "critical"
    Category    = "availability"
  }
}

# ============================================================================
# Queue Health Alarms
# ============================================================================

# Alarm: Slack DLQ Depth > 0 for 5 minutes
resource "aws_cloudwatch_metric_alarm" "slack_dlq_depth_nonzero" {
  alarm_name          = "lassare-${var.environment}-slack-dlq-depth-nonzero"
  alarm_description   = "Slack DLQ has messages (indicates persistent delivery failures)"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = "lassare-slack-notifications-dlq-${var.environment}"
  }

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "critical"
    Category    = "availability"
  }
}

# Alarm: Email DLQ Depth > 0 for 5 minutes
resource "aws_cloudwatch_metric_alarm" "email_dlq_depth_nonzero" {
  alarm_name          = "lassare-${var.environment}-email-dlq-depth-nonzero"
  alarm_description   = "Email DLQ has messages (indicates persistent delivery failures)"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = "lassare-email-notifications-dlq-${var.environment}"
  }

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "critical"
    Category    = "availability"
  }
}

# Alarm: Webhook DLQ Depth > 10 for 5 minutes
resource "aws_cloudwatch_metric_alarm" "webhook_dlq_depth_high" {
  alarm_name          = "lassare-${var.environment}-webhook-dlq-depth-high"
  alarm_description   = "Webhook DLQ depth exceeded 10 messages"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "webhook.dlq.depth"
  namespace           = "Lassare/Webhooks"
  period              = 300  # 5 minutes
  statistic           = "Average"
  threshold           = 10
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "availability"
  }
}

# Alarm: SQS Message Age > 300s for 5 minutes (backlog indicator)
resource "aws_cloudwatch_metric_alarm" "sqs_message_age_high_slack" {
  alarm_name          = "lassare-${var.environment}-sqs-message-age-high-slack"
  alarm_description   = "Slack notification queue message age exceeded 5 minutes (backlog)"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateAgeOfOldestMessage"
  namespace           = "AWS/SQS"
  period              = 300  # 5 minutes
  statistic           = "Maximum"
  threshold           = 300  # 5 minutes in seconds
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = "lassare-slack-notifications-${var.environment}"
  }

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "performance"
  }
}

resource "aws_cloudwatch_metric_alarm" "sqs_message_age_high_email" {
  alarm_name          = "lassare-${var.environment}-sqs-message-age-high-email"
  alarm_description   = "Email notification queue message age exceeded 5 minutes (backlog)"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateAgeOfOldestMessage"
  namespace           = "AWS/SQS"
  period              = 300  # 5 minutes
  statistic           = "Maximum"
  threshold           = 300  # 5 minutes in seconds
  treat_missing_data  = "notBreaching"

  dimensions = {
    QueueName = "lassare-email-notifications-${var.environment}"
  }

  alarm_actions = var.alarm_actions_enabled ? [aws_sns_topic.alerts.arn] : []

  tags = {
    Environment = var.environment
    Severity    = "warning"
    Category    = "performance"
  }
}

# ============================================================================
# Outputs
# ============================================================================

output "alarm_names" {
  description = "Names of all created alarms"
  value = [
    aws_cloudwatch_metric_alarm.api_latency_p95_high.alarm_name,
    aws_cloudwatch_metric_alarm.api_5xx_error_rate_high.alarm_name,
    aws_cloudwatch_metric_alarm.timeout_rate_high.alarm_name,
    aws_cloudwatch_metric_alarm.escalation_rate_high.alarm_name,
    aws_cloudwatch_metric_alarm.notification_latency_p95_high.alarm_name,
    aws_cloudwatch_metric_alarm.notification_success_rate_low.alarm_name,
    aws_cloudwatch_metric_alarm.slack_dlq_depth_nonzero.alarm_name,
    aws_cloudwatch_metric_alarm.email_dlq_depth_nonzero.alarm_name,
    aws_cloudwatch_metric_alarm.webhook_dlq_depth_high.alarm_name,
    aws_cloudwatch_metric_alarm.sqs_message_age_high_slack.alarm_name,
    aws_cloudwatch_metric_alarm.sqs_message_age_high_email.alarm_name
  ]
}

output "critical_alarms" {
  description = "Names of critical severity alarms"
  value = [
    aws_cloudwatch_metric_alarm.api_5xx_error_rate_high.alarm_name,
    aws_cloudwatch_metric_alarm.escalation_rate_high.alarm_name,
    aws_cloudwatch_metric_alarm.notification_success_rate_low.alarm_name,
    aws_cloudwatch_metric_alarm.slack_dlq_depth_nonzero.alarm_name,
    aws_cloudwatch_metric_alarm.email_dlq_depth_nonzero.alarm_name
  ]
}
