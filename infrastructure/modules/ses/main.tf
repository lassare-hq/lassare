/**
 * SES (Simple Email Service) Module
 *
 * Creates CloudWatch alarms for SES monitoring:
 * - Quota utilization (warning at 80%, critical at 95%)
 * - Sandbox mode detection (critical if enabled in production)
 * - Email deliverability monitoring
 *
 * CloudWatch alarms for SES quota and sandbox status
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

# CloudWatch Alarm: SES Quota Utilization Warning (>80%)
resource "aws_cloudwatch_metric_alarm" "ses_quota_warning" {
  count = var.create_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-ses-quota-warning"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "ses.quota.utilization"
  namespace           = var.metrics_namespace
  period              = "300" # 5 minutes
  statistic           = "Average"
  threshold           = var.quota_warning_threshold
  alarm_description   = "SES quota utilization exceeded ${var.quota_warning_threshold}% - consider requesting limit increase"
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-ses-quota-warning"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "warning"
      ManagedBy   = "terraform"
    }
  )
}

# CloudWatch Alarm: SES Quota Utilization Critical (>95%)
resource "aws_cloudwatch_metric_alarm" "ses_quota_critical" {
  count = var.create_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-ses-quota-critical"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "ses.quota.utilization"
  namespace           = var.metrics_namespace
  period              = "300" # 5 minutes
  statistic           = "Average"
  threshold           = var.quota_critical_threshold
  alarm_description   = "SES quota utilization CRITICAL (>${var.quota_critical_threshold}%) - email delivery may fail"
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-ses-quota-critical"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "critical"
      ManagedBy   = "terraform"
    }
  )
}

# CloudWatch Alarm: SES Sandbox Mode in Production
resource "aws_cloudwatch_metric_alarm" "ses_sandbox_mode" {
  count = var.create_alarms && var.environment == "prod" ? 1 : 0

  alarm_name          = "${var.name_prefix}-ses-sandbox-mode-prod"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "ses.sandbox.mode"
  namespace           = var.metrics_namespace
  period              = "300" # 5 minutes
  statistic           = "Maximum"
  threshold           = "0" # Alert if any value > 0 (meaning sandbox is enabled)
  alarm_description   = "CRITICAL: SES is in SANDBOX mode in production - email delivery to unverified addresses is BLOCKED"
  treat_missing_data  = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-ses-sandbox-mode-prod"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "critical"
      ManagedBy   = "terraform"
    }
  )
}

# CloudWatch Alarm: Email Deliverability Rate (target >99%)
resource "aws_cloudwatch_metric_alarm" "email_deliverability" {
  count = var.create_alarms && var.enable_deliverability_alarm ? 1 : 0

  alarm_name          = "${var.name_prefix}-email-deliverability-low"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = "2"
  threshold           = var.deliverability_threshold

  # Use metric math to calculate deliverability rate
  metric_query {
    id          = "deliverability"
    expression  = "(sent - bounces - complaints) / sent * 100"
    label       = "Email Deliverability Rate (%)"
    return_data = true
  }

  metric_query {
    id = "sent"
    metric {
      metric_name = "email.sent"
      namespace   = var.metrics_namespace
      period      = "3600" # 1 hour
      stat        = "Sum"
    }
  }

  metric_query {
    id = "bounces"
    metric {
      metric_name = "email.bounce.hard"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  metric_query {
    id = "complaints"
    metric {
      metric_name = "email.complaints"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  alarm_description  = "Email deliverability rate dropped below ${var.deliverability_threshold}% - investigate bounce/complaint patterns"
  treat_missing_data = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-email-deliverability-low"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "warning"
      ManagedBy   = "terraform"
    }
  )
}

# CloudWatch Alarm: High Bounce Rate
resource "aws_cloudwatch_metric_alarm" "email_bounce_rate" {
  count = var.create_alarms && var.enable_bounce_alarm ? 1 : 0

  alarm_name          = "${var.name_prefix}-email-bounce-rate-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "2"
  threshold           = var.bounce_rate_threshold

  # Calculate bounce rate
  metric_query {
    id          = "bounce_rate"
    expression  = "(hard_bounces + soft_bounces) / sent * 100"
    label       = "Email Bounce Rate (%)"
    return_data = true
  }

  metric_query {
    id = "hard_bounces"
    metric {
      metric_name = "email.bounce.hard"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  metric_query {
    id = "soft_bounces"
    metric {
      metric_name = "email.bounce.soft"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  metric_query {
    id = "sent"
    metric {
      metric_name = "email.sent"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  alarm_description  = "Email bounce rate exceeded ${var.bounce_rate_threshold}% - check email list quality"
  treat_missing_data = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-email-bounce-rate-high"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "warning"
      ManagedBy   = "terraform"
    }
  )
}

# CloudWatch Alarm: Spam Complaint Rate
resource "aws_cloudwatch_metric_alarm" "email_complaint_rate" {
  count = var.create_alarms && var.enable_complaint_alarm ? 1 : 0

  alarm_name          = "${var.name_prefix}-email-complaint-rate-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  threshold           = var.complaint_rate_threshold

  # Calculate complaint rate
  metric_query {
    id          = "complaint_rate"
    expression  = "complaints / sent * 100"
    label       = "Email Complaint Rate (%)"
    return_data = true
  }

  metric_query {
    id = "complaints"
    metric {
      metric_name = "email.complaints"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  metric_query {
    id = "sent"
    metric {
      metric_name = "email.sent"
      namespace   = var.metrics_namespace
      period      = "3600"
      stat        = "Sum"
    }
  }

  alarm_description  = "CRITICAL: Spam complaint rate exceeded ${var.complaint_rate_threshold}% - risk of SES account suspension"
  treat_missing_data = "notBreaching"

  alarm_actions = var.alarm_sns_topic_arn != "" ? [var.alarm_sns_topic_arn] : []

  tags = merge(
    var.tags,
    {
      Name        = "${var.name_prefix}-email-complaint-rate-high"
      Environment = var.environment
      Service     = "lassare-gateway"
      Severity    = "critical"
      ManagedBy   = "terraform"
    }
  )
}
