# DynamoDB Table Module

Terraform module for creating the Lassare Gateway DynamoDB table with single-table design.

## Features

- Single-table design with PK/SK
- GSI1 for project/company/user relationships
- GSI2 for timeout monitoring (critical for TimeoutService)
- KMS encryption at rest
- Point-in-time recovery
- TTL support for ephemeral data
- CloudWatch alarms for throttling

## Usage

```hcl
module "dynamodb" {
  source = "../../modules/dynamodb"

  table_name  = "lassare-main-dev"
  environment = "dev"
  billing_mode = "PAY_PER_REQUEST"

  enable_point_in_time_recovery = true
  enable_streams = false

  kms_key_arn = aws_kms_key.dynamodb.arn

  create_alarms = true
  alarm_sns_topic_arn = aws_sns_topic.alerts.arn

  tags = {
    Project = "lassare"
    Team    = "platform"
  }
}
```

## Data Model


### Primary Key Structure

- **PK**: Partition key (e.g., `REQ#{request_id}`, `COMP#{company_id}`)
- **SK**: Sort key (e.g., `METADATA`, `AUDIT#{timestamp}`)

### Global Secondary Indexes

#### GSI1 - Project/Company/User Relationships

Query patterns:
- Get all requests for a project: `GSI1PK = PROJ#{project_id}`
- Get all webhooks for a company: `GSI1PK = COMP#{company_id} AND begins_with(GSI1SK, "WEBHOOK#")`

#### GSI2 - Timeout Monitoring (CRITICAL)

Query pattern:
- Find pending requests needing processing: `GSI2PK = STATUS#pending AND GSI2SK < EXPIRES#{current_timestamp}`

### TTL Fields

- `ttl`: Unix timestamp for automatic item expiration
  - WebhookCircuitState: 24-hour auto-reset
  - RateLimitCounter: 1-minute auto-expiry

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|----------|
| table_name | Name of the DynamoDB table | string | - | yes |
| environment | Environment name | string | - | yes |
| billing_mode | Billing mode (PROVISIONED or PAY_PER_REQUEST) | string | PAY_PER_REQUEST | no |
| enable_point_in_time_recovery | Enable PITR | bool | true | no |
| enable_streams | Enable DynamoDB streams | bool | false | no |
| kms_key_arn | KMS key ARN for encryption | string | null | no |
| create_alarms | Create CloudWatch alarms | bool | true | no |
| alarm_sns_topic_arn | SNS topic for alarms | string | "" | no |

## Outputs

| Name | Description |
|------|-------------|
| table_name | DynamoDB table name |
| table_arn | DynamoDB table ARN |
| table_id | DynamoDB table ID |
| stream_arn | DynamoDB stream ARN (if enabled) |

## CloudWatch Alarms

The module creates the following alarms (if `create_alarms = true`):

- **Read Throttle**: Triggered when read throttle events exceed 10 in 5 minutes
- **Write Throttle**: Triggered when write throttle events exceed 10 in 5 minutes

## Notes

- **Lifecycle Protection**: `prevent_destroy` is enabled to protect production data
- **Billing Mode**: Use `PAY_PER_REQUEST` for MVP (scales automatically)
- **GSI2 is CRITICAL**: TimeoutService depends on this index for finding expiring requests
