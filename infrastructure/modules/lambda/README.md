# Lambda Function Module

Terraform module for creating Lambda functions for Lassare Gateway.

## Features

- Python 3.11 runtime
- Automatic CloudWatch log group creation
- IAM role and policies
- Optional VPC configuration
- Optional Dead Letter Queue
- Optional Function URL (for Web UI)
- Optional X-Ray tracing
- CloudWatch alarms for errors, throttles, and duration
- Custom IAM policies support

## Usage

### Basic Lambda Function

```hcl
module "api_handler" {
  source = "../../modules/lambda"

  function_name = "lassare-api-handler-dev"
  description   = "API Gateway Lambda handler"
  environment   = "dev"

  handler                 = "src.lambdas.api_handler.handler"
  runtime                 = "python3.11"
  deployment_package_path = "../../dist/api_handler.zip"

  timeout     = 30
  memory_size = 512

  environment_variables = {
    DYNAMODB_TABLE = "lassare-main-dev"
    ENVIRONMENT    = "dev"
    LOG_LEVEL      = "INFO"
  }

  custom_iam_policies = [
    {
      sid    = "DynamoDBAccess"
      effect = "Allow"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:Query",
        "dynamodb:UpdateItem"
      ]
      resources = [
        aws_dynamodb_table.main.arn,
        "${aws_dynamodb_table.main.arn}/index/*"
      ]
    }
  ]

  create_alarms = true
  alarm_sns_topic_arn = aws_sns_topic.alerts.arn

  tags = {
    Project = "lassare"
  }
}
```

### Lambda with Function URL (for Web UI)

```hcl
module "email_approval_handler" {
  source = "../../modules/lambda"

  function_name = "lassare-email-approval-dev"
  environment   = "dev"

  handler                 = "src.lambdas.email_approval.handler"
  deployment_package_path = "../../dist/email_approval.zip"

  # Enable Function URL for direct HTTP access
  create_function_url    = true
  function_url_auth_type = "NONE"  # Public access (JWT validation in handler)

  function_url_cors_config = {
    allow_credentials = true
    allow_headers     = ["Content-Type", "Authorization"]
    allow_methods     = ["GET", "POST"]
    allow_origins     = ["https://app.lassare.com"]
    expose_headers    = ["X-Request-ID"]
    max_age           = 3600
  }

  tags = {
    Project = "lassare"
  }
}
```

### Lambda with VPC Access

```hcl
module "vpc_lambda" {
  source = "../../modules/lambda"

  function_name = "lassare-vpc-function-dev"
  environment   = "dev"

  deployment_package_path = "../../dist/function.zip"

  # VPC configuration
  vpc_subnet_ids         = ["subnet-12345", "subnet-67890"]
  vpc_security_group_ids = [aws_security_group.lambda.id]

  tags = {
    Project = "lassare"
  }
}
```

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|----------|
| function_name | Lambda function name | string | - | yes |
| environment | Environment name | string | - | yes |
| deployment_package_path | Path to ZIP file | string | - | yes |
| handler | Function handler | string | main.handler | no |
| runtime | Lambda runtime | string | python3.11 | no |
| timeout | Timeout in seconds | number | 30 | no |
| memory_size | Memory in MB | number | 512 | no |
| environment_variables | Environment variables | map(string) | {} | no |
| custom_iam_policies | Custom IAM policies | list(object) | [] | no |
| enable_xray_tracing | Enable X-Ray tracing | bool | false | no |
| create_function_url | Create Function URL | bool | false | no |

## Outputs

| Name | Description |
|------|-------------|
| function_name | Lambda function name |
| function_arn | Lambda function ARN |
| function_invoke_arn | Lambda invoke ARN (for API Gateway) |
| function_url | Function URL (if created) |
| role_arn | IAM role ARN |
| log_group_name | CloudWatch log group name |

## Lambda Functions in Lassare

The Lassare Gateway uses the following Lambda functions:

1. **API Handler** (`api_handler.py`): FastAPI application for REST API
2. **Notification Worker** (`notification_worker.py`): SQS consumer for notifications
3. **Slack Events** (`slack_events.py`): Slack interactive events handler
4. **Email Approval** (`email_approval.py`): Email approval link handler
5. **Timeout Service** (`timeout_service.py`): Monitors and processes timeouts/escalations
6. **Webhook Worker** (`webhook_worker.py`): Delivers webhook notifications

## CloudWatch Alarms

The module creates the following alarms (if `create_alarms = true`):

- **Errors**: Triggered when errors exceed threshold (default: 5 in 5 minutes)
- **Throttles**: Triggered when throttles exceed 10 in 5 minutes
- **Duration**: Triggered when average duration exceeds threshold (optional)

## Notes

- **Cold Starts**: First invocation after deployment or inactivity may be slower
- **Concurrency**: Use `reserved_concurrent_executions` to prevent runaway costs
- **Logs**: Retention is set to 14 days by default (adjust for production)
- **X-Ray**: Enable for distributed tracing across services
