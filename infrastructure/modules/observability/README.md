# Observability Module

CloudWatch dashboards and alarms for Lassare Gateway monitoring.

**Implements**: dashboards and alarms

## Resources Created

### SNS Topic
- **lassare-alerts-{env}**: SNS topic for alarm notifications
  - Encrypted with AWS managed KMS key
  - Allows CloudWatch to publish alarms

### CloudWatch Dashboards (4)

1. **API Performance** (`lassare-{env}-api-performance`)
   - API latency (p50, p95, p99)
   - Request volume by endpoint
   - Error rates (4xx vs 5xx)
   - Error rate percentage

2. **Business KPIs** (`lassare-{env}-business-kpis`)
   - Approval vs rejection rates
   - Timeout rate (target <5%)
   - Escalation rate (target <10%)
   - Average decision time
   - Pending requests (real-time)

3. **Notification Health** (`lassare-{env}-notification-health`)
   - Delivery latency by channel (Slack, Email)
   - Notification success rate
   - Queue depths (Slack, Email, Webhook Retry)
   - DLQ depths (should be 0)

4. **System Health** (`lassare-{env}-system-health`)
   - Webhook circuit breaker states
   - Webhook delivery failures by reason
   - SQS message age (backlog indicator)
   - Lambda errors

### CloudWatch Alarms (11)

**API Performance:**
- `api-latency-p95-high`: p95 > 500ms for 2 periods
- `api-5xx-error-rate-high`: 5xx rate > 1% for 5 min

**Business KPIs:**
- `timeout-rate-high`: Timeout rate > 10% for 1 hour
- `escalation-rate-high`: Escalation rate > 25% for 1 hour

**Notification Health:**
- `notification-latency-p95-high`: p95 > 5000ms for 2 periods
- `notification-success-rate-low`: Success rate < 99% for 5 min

**Queue Health:**
- `slack-dlq-depth-nonzero`: Slack DLQ > 0 for 5 min
- `email-dlq-depth-nonzero`: Email DLQ > 0 for 5 min
- `webhook-dlq-depth-high`: Webhook DLQ > 10 for 5 min
- `sqs-message-age-high-slack`: Slack queue age > 300s for 5 min
- `sqs-message-age-high-email`: Email queue age > 300s for 5 min

## Usage

```hcl
module "observability" {
  source = "../../modules/observability"

  environment           = "prod"
  aws_region            = "us-east-1"
  alarm_actions_enabled = true
  alert_email           = "ops@example.com"  # Optional
}

# Use the SNS topic ARN for alarms
output "alerts_topic_arn" {
  value = module.observability.sns_topic_arn
}
```

## Alarm Severity Levels

- **Critical**: Immediate action required (service degradation)
  - 5xx error rate high
  - Escalation rate high
  - Notification success rate low
  - DLQ depths non-zero

- **Warning**: Investigation recommended (performance degradation)
  - API latency high
  - Timeout rate high
  - Notification latency high
  - Message age high

## Post-Deployment Steps

1. **Subscribe to SNS Topic**:
   ```bash
   aws sns subscribe \
     --topic-arn arn:aws:sns:us-east-1:ACCOUNT:lassare-alerts-prod \
     --protocol email \
     --notification-endpoint ops@example.com
   ```

2. **Confirm Email Subscription**: Check inbox and confirm subscription

3. **Test Alarms**: Manually trigger test alarms to verify notifications

4. **Integrate with PagerDuty/Slack** (optional):
   - Create PagerDuty integration
   - Subscribe PagerDuty email to SNS topic
   - Or use AWS Chatbot for Slack integration

## Metrics Reference

All custom metrics are published under these namespaces:
- `Lassare/API` - API performance metrics
- `Lassare/Business` - Business KPI metrics
- `Lassare/Notifications` - Notification delivery metrics
- `Lassare/Webhooks` - Webhook delivery metrics

See `src/utils/observability.py` for metric emission code.

## Terraform Backend

This module should be deployed with Terraform backend configured:

```hcl
terraform {
  backend "s3" {
    bucket = "lassare-terraform-state"
    key    = "observability/${environment}/terraform.tfstate"
    region = "us-east-1"
  }
}
```
