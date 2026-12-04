# SES CloudWatch Alarms Module

Terraform module for AWS SES monitoring and alerting.

## Features

Creates CloudWatch alarms for:
- **SES Quota Utilization** (T048g requirement)
  - Warning at 80% utilization
  - Critical at 95% utilization
- **SES Sandbox Mode Detection** (T048g requirement)
  - Critical alert if sandbox mode is enabled in production
- **Email Deliverability Rate**
  - Alert if deliverability drops below 99%
- **Bounce Rate Monitoring**
  - Alert if bounce rate exceeds 5% (AWS best practice)
- **Spam Complaint Rate**
  - Critical alert if complaint rate exceeds 0.1% (AWS threshold)

## Usage

```hcl
module "ses_alarms" {
  source = "../../modules/ses"

  name_prefix  = "lassare-${var.environment}"
  environment  = var.environment

  # CloudWatch metrics namespace (must match Python code)
  metrics_namespace = "Lassare/Email"

  # SNS topic for alarm notifications
  alarm_sns_topic_arn = aws_sns_topic.alerts.arn

  # Thresholds (optional, defaults shown)
  quota_warning_threshold      = 80    # % of quota
  quota_critical_threshold     = 95    # % of quota
  deliverability_threshold     = 99.0  # % deliverability
  bounce_rate_threshold        = 5.0   # % bounce rate
  complaint_rate_threshold     = 0.1   # % complaint rate

  tags = {
    Project     = "lassare"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}
```

## Requirements

### Python Code Integration

The Python code must emit these CloudWatch metrics (already implemented in T048e):

```python
# src/services/ses_monitor.py
metrics.put_metric("ses.quota.utilization", utilization)
metrics.put_metric("ses.sandbox.mode", 1 if is_sandbox else 0)

# src/connectors/email.py
metrics.put_metric("email.sent", 1)
metrics.put_metric("email.bounce.hard", 1)
metrics.put_metric("email.bounce.soft", 1)
metrics.put_metric("email.complaints", 1)
```

### SNS Topic

Create an SNS topic for alarm notifications:

```hcl
resource "aws_sns_topic" "ses_alerts" {
  name = "lassare-ses-alerts-${var.environment}"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.ses_alerts.arn
  protocol  = "email"
  endpoint  = "alerts@example.com"
}
```

## Alarm Details

### SES Quota Utilization Alarms

- **Warning (80%)**: Time to request quota increase from AWS
- **Critical (95%)**: Risk of hitting send limit and email delivery failures
- **Period**: 5 minutes
- **Evaluation**: 1 period

### Sandbox Mode Alarm (Production Only)

- **Trigger**: `ses.sandbox.mode > 0`
- **Severity**: Critical
- **Impact**: Email delivery to unverified addresses is BLOCKED
- **Action**: Request production access from AWS SES

### Deliverability Rate Alarm

- **Formula**: `(sent - bounces - complaints) / sent * 100`
- **Threshold**: < 99%
- **Period**: 1 hour
- **Evaluation**: 2 periods

### Bounce Rate Alarm

- **Formula**: `(hard_bounces + soft_bounces) / sent * 100`
- **Threshold**: > 5%
- **AWS Recommendation**: Keep below 5% to maintain good sender reputation

### Complaint Rate Alarm

- **Formula**: `complaints / sent * 100`
- **Threshold**: > 0.1%
- **AWS Warning**: Exceeding 0.1% can result in account suspension

## AWS SES Best Practices

From AWS documentation:
- **Bounce Rate**: Keep below 5%
- **Complaint Rate**: Keep below 0.1%
- **Deliverability**: Target >99%
- **Sandbox Mode**: Request production access before launch
- **Quota**: Monitor utilization and request increases proactively

## Testing

After applying this module:

1. **Verify alarms exist**:
   ```bash
   aws cloudwatch describe-alarms --alarm-name-prefix lassare-prod-ses
   ```

2. **Test alarm (dev/staging only)**:
   ```bash
   # Put a test metric to trigger alarm
   aws cloudwatch put-metric-data \
     --namespace Lassare/Email \
     --metric-name ses.quota.utilization \
     --value 85
   ```

3. **Check alarm state**:
   ```bash
   aws cloudwatch describe-alarm-history \
     --alarm-name lassare-prod-ses-quota-warning
   ```

## Outputs

- `quota_warning_alarm_arn`: ARN of quota warning alarm
- `quota_critical_alarm_arn`: ARN of quota critical alarm
- `sandbox_mode_alarm_arn`: ARN of sandbox mode alarm
- `deliverability_alarm_arn`: ARN of deliverability alarm
- `bounce_rate_alarm_arn`: ARN of bounce rate alarm
- `complaint_rate_alarm_arn`: ARN of complaint rate alarm
- `alarm_names`: List of all created alarm names

## Related Tasks

- T048e: CloudWatch metrics implementation (Python code) ✅
- T048f: SESQuotaMonitor service ✅
- T048g: CloudWatch alarms (this module) ✅

## References

- [AWS SES Monitoring](https://docs.aws.amazon.com/ses/latest/dg/monitor-sending-activity.html)
- [AWS SES Reputation Metrics](https://docs.aws.amazon.com/ses/latest/dg/monitor-sender-reputation.html)
- [CloudWatch Metric Math](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/using-metric-math.html)
