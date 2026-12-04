/**
 * SES Module Outputs
 */

output "quota_warning_alarm_arn" {
  description = "ARN of the SES quota warning alarm"
  value       = var.create_alarms ? aws_cloudwatch_metric_alarm.ses_quota_warning[0].arn : null
}

output "quota_critical_alarm_arn" {
  description = "ARN of the SES quota critical alarm"
  value       = var.create_alarms ? aws_cloudwatch_metric_alarm.ses_quota_critical[0].arn : null
}

output "sandbox_mode_alarm_arn" {
  description = "ARN of the SES sandbox mode alarm (prod only)"
  value       = var.create_alarms && var.environment == "prod" ? aws_cloudwatch_metric_alarm.ses_sandbox_mode[0].arn : null
}

output "deliverability_alarm_arn" {
  description = "ARN of the email deliverability alarm"
  value       = var.create_alarms && var.enable_deliverability_alarm ? aws_cloudwatch_metric_alarm.email_deliverability[0].arn : null
}

output "bounce_rate_alarm_arn" {
  description = "ARN of the email bounce rate alarm"
  value       = var.create_alarms && var.enable_bounce_alarm ? aws_cloudwatch_metric_alarm.email_bounce_rate[0].arn : null
}

output "complaint_rate_alarm_arn" {
  description = "ARN of the email complaint rate alarm"
  value       = var.create_alarms && var.enable_complaint_alarm ? aws_cloudwatch_metric_alarm.email_complaint_rate[0].arn : null
}

output "alarm_names" {
  description = "List of created alarm names"
  value = compact([
    var.create_alarms ? aws_cloudwatch_metric_alarm.ses_quota_warning[0].alarm_name : "",
    var.create_alarms ? aws_cloudwatch_metric_alarm.ses_quota_critical[0].alarm_name : "",
    var.create_alarms && var.environment == "prod" ? aws_cloudwatch_metric_alarm.ses_sandbox_mode[0].alarm_name : "",
    var.create_alarms && var.enable_deliverability_alarm ? aws_cloudwatch_metric_alarm.email_deliverability[0].alarm_name : "",
    var.create_alarms && var.enable_bounce_alarm ? aws_cloudwatch_metric_alarm.email_bounce_rate[0].alarm_name : "",
    var.create_alarms && var.enable_complaint_alarm ? aws_cloudwatch_metric_alarm.email_complaint_rate[0].alarm_name : "",
  ])
}
