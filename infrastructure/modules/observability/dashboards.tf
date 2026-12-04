# CloudWatch Dashboards for Lassare Gateway
# CloudWatch dashboard definitions
#
# Creates 4 dashboards per T013g:
# 1. API Performance: Latency trends, error rates, request volume
# 2. Business KPIs: Approval/rejection rates, timeout rates, avg decision time
# 3. Notification Health: Delivery latency, success rates, queue depths
# 4. System Health: SQS queues, webhook circuits, rate limits

# Dashboard 1: API Performance
resource "aws_cloudwatch_dashboard" "api_performance" {
  count          = var.create_dashboards ? 1 : 0
  dashboard_name = "lassare-${var.environment}-api-performance"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric"
        properties = {
          title   = "API Latency (p50, p95, p99)"
          region  = var.aws_region
          metrics = [
            ["Lassare/API", "api.latency.p50", { stat = "Average", label = "p50" }],
            ["Lassare/API", "api.latency.p95", { stat = "Average", label = "p95" }],
            ["Lassare/API", "api.latency.p99", { stat = "Average", label = "p99" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              max   = 1000
              label = "Milliseconds"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Request Volume by Endpoint"
          region  = var.aws_region
          metrics = [
            ["Lassare/API", "api.requests.count", { stat = "Sum", label = "/v1/pause" }],
            ["Lassare/API", "api.requests.count", { stat = "Sum", label = "/v1/decision" }],
            ["Lassare/API", "api.requests.count", { stat = "Sum", label = "/v1/requests" }],
            ["Lassare/API", "api.requests.count", { stat = "Sum", label = "/v1/webhooks" }]
          ]
          period = 300
          yAxis = {
            left = {
              label = "Requests"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Error Rates (4xx vs 5xx)"
          region  = var.aws_region
          metrics = [
            ["Lassare/API", "api.errors.4xx.count", { stat = "Sum", label = "4xx Errors" }],
            ["Lassare/API", "api.errors.5xx.count", { stat = "Sum", label = "5xx Errors" }]
          ]
          period = 300
          yAxis = {
            left = {
              label = "Error Count"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Error Rate %"
          region  = var.aws_region
          metrics = [
            ["Lassare/API", "api.errors.rate", { stat = "Average" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              max   = 100
              label = "Percentage"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 1
                label = "Target <1%"
                fill  = "above"
                color = "#d13212"
              }
            ]
          }
        }
      }
    ]
  })
}

# Dashboard 2: Business KPIs
resource "aws_cloudwatch_dashboard" "business_kpis" {
  count          = var.create_dashboards ? 1 : 0
  dashboard_name = "lassare-${var.environment}-business-kpis"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric"
        properties = {
          title   = "Approval vs Rejection Rate"
          region  = var.aws_region
          metrics = [
            ["Lassare/Business", "decisions.approval_rate", { stat = "Average", label = "Approval Rate" }],
            ["Lassare/Business", "decisions.rejection_rate", { stat = "Average", label = "Rejection Rate" }]
          ]
          period = 3600
          yAxis = {
            left = {
              min   = 0
              max   = 100
              label = "Percentage"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Timeout Rate (Target <5%)"
          region  = var.aws_region
          metrics = [
            ["Lassare/Business", "requests.timeout_rate", { stat = "Average" }]
          ]
          period = 3600
          yAxis = {
            left = {
              min   = 0
              max   = 100
              label = "Percentage"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 5
                label = "Target <5%"
                fill  = "above"
                color = "#ff9900"
              },
              {
                value = 10
                label = "Critical >10%"
                fill  = "above"
                color = "#d13212"
              }
            ]
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Escalation Rate (Target <10%)"
          region  = var.aws_region
          metrics = [
            ["Lassare/Business", "requests.escalation_rate", { stat = "Average" }]
          ]
          period = 3600
          yAxis = {
            left = {
              min   = 0
              max   = 100
              label = "Percentage"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 10
                label = "Target <10%"
                fill  = "above"
                color = "#ff9900"
              },
              {
                value = 25
                label = "Critical >25%"
                fill  = "above"
                color = "#d13212"
              }
            ]
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Average Decision Time"
          region  = var.aws_region
          metrics = [
            ["Lassare/Business", "requests.avg_decision_time", { stat = "Average" }]
          ]
          period = 3600
          yAxis = {
            left = {
              label = "Seconds"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Pending Requests (Real-time)"
          region  = var.aws_region
          metrics = [
            ["Lassare/Business", "requests.pending.gauge", { stat = "Average" }]
          ]
          period = 60
          yAxis = {
            left = {
              min   = 0
              label = "Count"
            }
          }
        }
      }
    ]
  })
}

# Dashboard 3: Notification Health
resource "aws_cloudwatch_dashboard" "notification_health" {
  count          = var.create_dashboards ? 1 : 0
  dashboard_name = "lassare-${var.environment}-notification-health"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric"
        properties = {
          title   = "Notification Delivery Latency by Channel"
          region  = var.aws_region
          metrics = [
            ["Lassare/Notifications", "notification.delivery.latency", { stat = "Average", label = "Slack p95" }],
            ["Lassare/Notifications", "notification.delivery.latency", { stat = "Average", label = "Email p95" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              label = "Milliseconds"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 5000
                label = "Target <5s"
                fill  = "above"
                color = "#d13212"
              }
            ]
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Notification Success Rate"
          region  = var.aws_region
          metrics = [
            ["Lassare/Notifications", "notification.success_rate", { stat = "Average" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              max   = 100
              label = "Percentage"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 99
                label = "Target >99%"
                fill  = "below"
                color = "#d13212"
              }
            ]
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Queue Depths"
          region  = var.aws_region
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-slack-notifications-${var.environment}", { label = "Slack Queue" }],
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-email-notifications-${var.environment}", { label = "Email Queue" }],
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-webhook-retry-queue-${var.environment}", { label = "Webhook Retry" }]
          ]
          period = 60
          yAxis = {
            left = {
              min   = 0
              label = "Messages"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "DLQ Depths (Should be 0)"
          region  = var.aws_region
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-slack-notifications-dlq-${var.environment}", { label = "Slack DLQ" }],
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-email-notifications-dlq-${var.environment}", { label = "Email DLQ" }],
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", "lassare-webhook-dlq-${var.environment}", { label = "Webhook DLQ" }]
          ]
          period = 60
          yAxis = {
            left = {
              min   = 0
              label = "Messages"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 1
                label = "Alert >0"
                fill  = "above"
                color = "#d13212"
              }
            ]
          }
        }
      }
    ]
  })
}

# Dashboard 4: System Health
resource "aws_cloudwatch_dashboard" "system_health" {
  count          = var.create_dashboards ? 1 : 0
  dashboard_name = "lassare-${var.environment}-system-health"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric"
        properties = {
          title   = "Webhook Circuit Breaker States"
          region  = var.aws_region
          metrics = [
            ["Lassare/Webhooks", "webhook.circuit_state", { stat = "Average" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              max   = 2
              label = "State (0=CLOSED, 1=HALF_OPEN, 2=OPEN)"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Webhook Delivery Failures"
          region  = var.aws_region
          metrics = [
            ["Lassare/Webhooks", "webhook.delivery.failures", { stat = "Sum", label = "Timeout" }],
            ["Lassare/Webhooks", "webhook.delivery.failures", { stat = "Sum", label = "HTTP Error" }],
            ["Lassare/Webhooks", "webhook.delivery.failures", { stat = "Sum", label = "Circuit Open" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              label = "Failures"
            }
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "SQS Message Age (Backlog Indicator)"
          region  = var.aws_region
          metrics = [
            ["AWS/SQS", "ApproximateAgeOfOldestMessage", "QueueName", "lassare-slack-notifications-${var.environment}", { label = "Slack Queue" }],
            ["AWS/SQS", "ApproximateAgeOfOldestMessage", "QueueName", "lassare-email-notifications-${var.environment}", { label = "Email Queue" }]
          ]
          period = 60
          yAxis = {
            left = {
              min   = 0
              label = "Seconds"
            }
          }
          annotations = {
            horizontal = [
              {
                value = 300
                label = "Alert >5min"
                fill  = "above"
                color = "#ff9900"
              }
            ]
          }
        }
      },
      {
        type = "metric"
        properties = {
          title   = "Lambda Errors"
          region  = var.aws_region
          metrics = [
            ["AWS/Lambda", "Errors", "FunctionName", "lassare-notification-worker-${var.environment}", { label = "Notification Worker", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", "lassare-webhook-delivery-${var.environment}", { label = "Webhook Delivery", stat = "Sum" }],
            ["AWS/Lambda", "Errors", "FunctionName", "lassare-timeout-monitor-${var.environment}", { label = "Timeout Monitor", stat = "Sum" }]
          ]
          period = 300
          yAxis = {
            left = {
              min   = 0
              label = "Errors"
            }
          }
        }
      }
    ]
  })
}

# Outputs
output "api_performance_dashboard_name" {
  description = "Name of API Performance dashboard"
  value       = var.create_dashboards ? aws_cloudwatch_dashboard.api_performance[0].dashboard_name : ""
}

output "business_kpis_dashboard_name" {
  description = "Name of Business KPIs dashboard"
  value       = var.create_dashboards ? aws_cloudwatch_dashboard.business_kpis[0].dashboard_name : ""
}

output "notification_health_dashboard_name" {
  description = "Name of Notification Health dashboard"
  value       = var.create_dashboards ? aws_cloudwatch_dashboard.notification_health[0].dashboard_name : ""
}

output "system_health_dashboard_name" {
  description = "Name of System Health dashboard"
  value       = var.create_dashboards ? aws_cloudwatch_dashboard.system_health[0].dashboard_name : ""
}
