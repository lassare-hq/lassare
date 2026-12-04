# CloudWatch Configuration for Portal Monitoring
# Daily maintenance Lambda and EventBridge rules

# ========================================================================
# Daily Maintenance Lambda
# Consolidated job for: invitation expiry, approver verification expiry,
# and anniversary-based usage reset
# ========================================================================

resource "aws_lambda_function" "daily_maintenance" {
  function_name = "lassare-portal-daily-maintenance-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "portal.backend.src.lambdas.daily_maintenance.handler"
  runtime       = "python3.11"
  timeout       = 300 # 5 minutes
  memory_size   = 512

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT        = var.environment
      PORTAL_TABLE_NAME  = aws_dynamodb_table.portal.name
      GATEWAY_TABLE_NAME = "lassare-main-${var.environment}" # For Slack message deletion (bot token lookup)
      LOG_LEVEL          = "INFO"
    }
  }

  tags = {
    Name        = "daily-maintenance-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CloudWatch log group for daily maintenance Lambda
resource "aws_cloudwatch_log_group" "daily_maintenance" {
  name              = "/aws/lambda/${aws_lambda_function.daily_maintenance.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "daily-maintenance-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# ========================================================================
# EventBridge Rule for Daily Maintenance (00:00 UTC)
# ========================================================================

resource "aws_cloudwatch_event_rule" "daily_maintenance" {
  name                = "lassare-portal-daily-maintenance-${var.environment}"
  description         = "Trigger maintenance hourly for timezone-aware operations"
  schedule_expression = "cron(0 * * * ? *)" # Hourly at :00

  tags = {
    Name        = "daily-maintenance-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_event_target" "daily_maintenance" {
  rule      = aws_cloudwatch_event_rule.daily_maintenance.name
  target_id = "DailyMaintenanceLambda"
  arn       = aws_lambda_function.daily_maintenance.arn
}

# Allow EventBridge to invoke daily maintenance Lambda
resource "aws_lambda_permission" "allow_eventbridge_daily_maintenance" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.daily_maintenance.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.daily_maintenance.arn
}

# ========================================================================
# CloudWatch Alarm for Daily Maintenance Failures
# ========================================================================

resource "aws_cloudwatch_metric_alarm" "daily_maintenance_errors" {
  alarm_name          = "lassare-portal-daily-maintenance-errors-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = "300" # 5 minutes
  statistic           = "Sum"
  threshold           = "0"
  alarm_description   = "Alert when daily maintenance Lambda fails"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.daily_maintenance.function_name
  }

  tags = {
    Name        = "daily-maintenance-errors-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# ========================================================================
# Digest Email Lambda and EventBridge Rule
# ========================================================================

# Digest email Lambda - sends daily/weekly activity summaries
resource "aws_lambda_function" "digest_email" {
  function_name = "lassare-portal-digest-email-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "portal.backend.src.lambdas.digest_email.handler"
  runtime       = "python3.11"
  timeout       = 300 # 5 minutes - may process many companies
  memory_size   = 512

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      PORTAL_TABLE_NAME = aws_dynamodb_table.portal.name
      PORTAL_URL        = var.environment == "prod" ? "https://portal.lassare.com" : "https://portal-dev.lassare.com"
      CDN_BASE_URL      = var.environment == "prod" ? "https://assets.lassare.com" : "https://assets-dev.lassare.com"
      LOG_LEVEL         = "INFO"
    }
  }

  tags = {
    Name        = "digest-email-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CloudWatch log group for digest email Lambda
resource "aws_cloudwatch_log_group" "digest_email" {
  name              = "/aws/lambda/${aws_lambda_function.digest_email.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "digest-email-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# EventBridge rule - runs hourly to check for companies at 9am local
resource "aws_cloudwatch_event_rule" "digest_email" {
  name                = "lassare-portal-digest-email-${var.environment}"
  description         = "Trigger digest email check every hour"
  schedule_expression = "cron(0 * * * ? *)" # Every hour at :00

  tags = {
    Name        = "digest-email-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_event_target" "digest_email" {
  rule      = aws_cloudwatch_event_rule.digest_email.name
  target_id = "DigestEmailLambda"
  arn       = aws_lambda_function.digest_email.arn
}

# Allow EventBridge to invoke digest email Lambda
resource "aws_lambda_permission" "allow_eventbridge_digest_email" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.digest_email.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.digest_email.arn
}

# CloudWatch alarm for digest email failures
resource "aws_cloudwatch_metric_alarm" "digest_email_errors" {
  alarm_name          = "lassare-portal-digest-email-errors-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = "3600" # 1 hour (matches invocation frequency)
  statistic           = "Sum"
  threshold           = "0"
  alarm_description   = "Alert when digest email Lambda fails"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.digest_email.function_name
  }

  tags = {
    Name        = "digest-email-errors-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# ========================================================================
# Terms Change Notification Lambda
# Sends email notifications 30 days before policy changes take effect
# ========================================================================

resource "aws_lambda_function" "terms_change_notification" {
  function_name = "lassare-portal-terms-notification-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "portal.backend.src.lambdas.terms_change_notification.handler"
  runtime       = "python3.11"
  timeout       = 300 # 5 minutes
  memory_size   = 512

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      PORTAL_TABLE_NAME = aws_dynamodb_table.portal.name
      LOG_LEVEL         = "INFO"
      SES_SENDER_EMAIL  = "notifications@lassare.com"
      SES_REGION        = "us-east-1"
      PORTAL_URL        = var.environment == "prod" ? "https://portal.lassare.com" : "https://portal-dev.lassare.com"
      CDN_BASE_URL      = var.environment == "prod" ? "https://assets.lassare.com" : "https://assets-dev.lassare.com"
      # These are set via environment variables when a policy change is scheduled:
      # TERMS_EFFECTIVE_DATE     = ""  # e.g., "2026-02-15"
      # UPCOMING_TERMS_VERSION   = ""  # e.g., "2026-02"
      # PRIVACY_EFFECTIVE_DATE   = ""  # e.g., "2026-02-15"
      # UPCOMING_PRIVACY_VERSION = ""  # e.g., "2026-02"
      # DPA_EFFECTIVE_DATE       = ""  # e.g., "2026-02-15"
      # UPCOMING_DPA_VERSION     = ""  # e.g., "2026-02"
    }
  }

  tags = {
    Name        = "terms-notification-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CloudWatch Log Group for terms notification Lambda
resource "aws_cloudwatch_log_group" "terms_notification_logs" {
  name              = "/aws/lambda/${aws_lambda_function.terms_change_notification.function_name}"
  retention_in_days = 30

  tags = {
    Name        = "terms-notification-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# EventBridge Rule for daily terms change check (08:00 UTC)
resource "aws_cloudwatch_event_rule" "terms_change_notification" {
  name                = "lassare-portal-terms-notification-${var.environment}"
  description         = "Check daily for upcoming policy changes"
  schedule_expression = "cron(0 8 * * ? *)" # Daily at 08:00 UTC

  tags = {
    Name        = "terms-notification-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_event_target" "terms_change_notification" {
  rule      = aws_cloudwatch_event_rule.terms_change_notification.name
  target_id = "TermsChangeNotificationLambda"
  arn       = aws_lambda_function.terms_change_notification.arn
}

# Allow EventBridge to invoke terms notification Lambda
resource "aws_lambda_permission" "allow_eventbridge_terms_notification" {
  statement_id  = "AllowExecutionFromEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.terms_change_notification.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.terms_change_notification.arn
}

# CloudWatch alarm for terms notification failures
resource "aws_cloudwatch_metric_alarm" "terms_notification_errors" {
  alarm_name          = "lassare-portal-terms-notification-errors-${var.environment}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = "1"
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = "86400" # 24 hours (matches daily invocation)
  statistic           = "Sum"
  threshold           = "0"
  alarm_description   = "Alert when terms change notification Lambda fails"
  treat_missing_data  = "notBreaching"

  dimensions = {
    FunctionName = aws_lambda_function.terms_change_notification.function_name
  }

  tags = {
    Name        = "terms-notification-errors-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Outputs
output "daily_maintenance_rule_arn" {
  description = "Daily maintenance EventBridge rule ARN"
  value       = aws_cloudwatch_event_rule.daily_maintenance.arn
}

output "digest_email_rule_arn" {
  description = "Digest email EventBridge rule ARN"
  value       = aws_cloudwatch_event_rule.digest_email.arn
}

# ========================================================================
# SNS Topic for Admin Notifications (signups)
# ========================================================================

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
