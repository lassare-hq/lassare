/**
 * Lassare Gateway - Dev Environment
 *
 * Example Terraform configuration showing how to use the infrastructure modules.
 * Adjust variables and resource names for your environment.
 */

terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Backend configuration (uncomment and configure for remote state)
  # backend "s3" {
  #   bucket         = "lassare-terraform-state"
  #   key            = "dev/terraform.tfstate"
  #   region         = "us-east-1"
  #   encrypt        = true
  #   dynamodb_table = "lassare-terraform-locks"
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "lassare"
      Environment = "dev"
      ManagedBy   = "terraform"
    }
  }
}

# Data sources
data "aws_caller_identity" "current" {}

# Local variables
locals {
  environment = "dev"
  api_name    = "lassare-api-${local.environment}"
  table_name  = "lassare-main-${local.environment}"
}

# ============================================================================
# DynamoDB Table
# ============================================================================

module "dynamodb" {
  source = "../../modules/dynamodb"

  table_name  = local.table_name
  environment = local.environment

  # Use on-demand billing for dev (automatic scaling)
  billing_mode = "PAY_PER_REQUEST"

  # Enable point-in-time recovery
  enable_point_in_time_recovery = true

  # Disable streams for dev (can enable for event-driven testing)
  enable_streams = false

  # KMS encryption (optional - uses AWS managed key if not provided)
  # kms_key_arn = aws_kms_key.dynamodb.arn

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = module.observability.sns_topic_arn

  tags = {
    Component = "database"
  }
}

# ============================================================================
# SQS Queues
# ============================================================================

# Notification Queue
module "notification_queue" {
  source = "../../modules/sqs"

  queue_name  = "lassare-notifications-${local.environment}"
  environment = local.environment

  # Visibility timeout should match Lambda timeout + buffer
  visibility_timeout = 90 # Worker Lambda timeout (60s) + 30s buffer

  # Message retention
  message_retention = 345600 # 4 days

  # DLQ configuration
  max_receive_count     = 3
  dlq_message_retention = 1209600 # 14 days

  # CloudWatch alarms
  create_alarms              = true
  dlq_alarm_threshold        = 1 # Alert on any DLQ message
  message_age_alarm_threshold = 300 # 5 minutes

  # Wire to observability SNS topic
  alarm_sns_topic_arn = module.observability.sns_topic_arn

  tags = {
    Component = "messaging"
  }
}

# ============================================================================
# Lambda Functions
# ============================================================================

# API Handler Lambda
module "api_handler" {
  source = "../../modules/lambda"

  function_name = "${local.api_name}-handler"
  description   = "API Gateway Lambda handler for Lassare"
  environment   = local.environment

  # Lambda configuration
  handler                 = "src.lambdas.api_handler.lambda_handler"
  runtime                 = "python3.11"
  deployment_package_path = "${path.module}/../../../dist/api_handler.zip"

  timeout     = 30
  memory_size = 1024  # Increased from 512MB for better performance (2x CPU power)

  # Environment variables
  environment_variables = {
    DYNAMODB_TABLE_NAME    = module.dynamodb.table_name
    DYNAMODB_TABLE         = module.dynamodb.table_name  # Used by websocket_push utility
    NOTIFICATION_QUEUE_URL = module.notification_queue.queue_url
    ENVIRONMENT            = local.environment
    LOG_LEVEL              = "INFO"
    JWT_SECRET_NAME        = "lassare/dev/jwt-secret"
    APP_WEB_URL            = var.app_web_url
    WEBSOCKET_ENDPOINT     = "https://abcdef1234.execute-api.${var.aws_region}.amazonaws.com/${local.environment}"
  }

  # IAM policies for DynamoDB access
  custom_iam_policies = [
    {
      sid    = "DynamoDBAccess"
      effect = "Allow"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:Query",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:Scan",
        "dynamodb:BatchGetItem",
        "dynamodb:BatchWriteItem"
      ]
      resources = [
        module.dynamodb.table_arn,
        "${module.dynamodb.table_arn}/index/*"
      ]
    },
    {
      sid    = "PortalDynamoDBAccess"
      effect = "Allow"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:Query"
      ]
      resources = [
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}",
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}/index/*"
      ]
    },
    {
      sid    = "SecretsManagerAccess"
      effect = "Allow"
      actions = [
        "secretsmanager:GetSecretValue"
      ]
      resources = [
        "arn:aws:secretsmanager:${var.aws_region}:*:secret:lassare/${local.environment}/*"
      ]
    },
    {
      sid    = "SQSAccess"
      effect = "Allow"
      actions = [
        "sqs:SendMessage",
        "sqs:GetQueueAttributes"
      ]
      resources = [
        module.notification_queue.queue_arn
      ]
    },
    {
      sid    = "CloudWatchMetrics"
      effect = "Allow"
      actions = [
        "cloudwatch:PutMetricData"
      ]
      resources = ["*"]
    },
    {
      sid    = "WebSocketManageConnections"
      effect = "Allow"
      actions = [
        "execute-api:ManageConnections"
      ]
      resources = [
        "arn:aws:execute-api:${var.aws_region}:${data.aws_caller_identity.current.account_id}:abcdef1234/*"
      ]
    }
  ]

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = "" # Add SNS topic ARN

  tags = {
    Component = "api"
  }
}

# Note: Provisioned concurrency requires published Lambda versions
# For now, we're relying on memory upgrade (512MB → 1024MB) for performance
# TODO: Implement versioning + provisioned concurrency if needed after testing

# Notification Worker Lambda (for SQS processing)
module "notification_worker" {
  source = "../../modules/lambda"

  function_name = "${local.api_name}-notification-worker"
  description   = "SQS worker for processing notification messages"
  environment   = local.environment

  # Lambda configuration
  handler                 = "src.lambdas.notification_worker.lambda_handler"
  runtime                 = "python3.11"
  deployment_package_path = "${path.module}/../../../dist/notification_worker.zip"

  timeout     = 90  # Needs 65s+ for webhook retries (0s, 5s, 15s, 45s)
  memory_size = 512

  # Environment variables
  environment_variables = {
    DYNAMODB_TABLE_NAME = module.dynamodb.table_name
    ENVIRONMENT         = local.environment
    LOG_LEVEL           = "INFO"
    SES_FROM_EMAIL      = "notifications@lassare.com"
    APP_WEB_URL         = var.app_web_url
    JWT_SECRET_NAME     = "lassare/dev/jwt-secret"
  }

  # IAM policies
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
        module.dynamodb.table_arn,
        "${module.dynamodb.table_arn}/index/*"
      ]
    },
    {
      sid    = "SecretsManagerAccess"
      effect = "Allow"
      actions = [
        "secretsmanager:GetSecretValue"
      ]
      resources = [
        "arn:aws:secretsmanager:${var.aws_region}:*:secret:lassare/${local.environment}/*"
      ]
    },
    {
      sid    = "SQSAccess"
      effect = "Allow"
      actions = [
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes",
        "sqs:ChangeMessageVisibility"
      ]
      resources = [
        module.notification_queue.queue_arn
      ]
    },
    {
      sid    = "SESAccess"
      effect = "Allow"
      actions = [
        "ses:SendEmail",
        "ses:SendRawEmail",
        "ses:GetSendQuota",
        "ses:GetAccountSendingEnabled"
      ]
      resources = ["*"]
    },
    {
      sid    = "CloudWatchMetrics"
      effect = "Allow"
      actions = [
        "cloudwatch:PutMetricData"
      ]
      resources = ["*"]
    },
    {
      sid    = "PortalTableAccess"
      effect = "Allow"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:UpdateItem",
        "dynamodb:Query"
      ]
      resources = [
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}",
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}/index/*"
      ]
    },
    {
      sid    = "TeamsSecretsAccess"
      effect = "Allow"
      actions = [
        "secretsmanager:GetSecretValue",
        "secretsmanager:PutSecretValue"
      ]
      resources = [
        "arn:aws:secretsmanager:${var.aws_region}:*:secret:lassare/${local.environment}/teams-*"
      ]
    }
  ]

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = ""

  tags = {
    Component = "notifications"
  }
}

# SQS Event Source Mapping for Notification Worker
resource "aws_lambda_event_source_mapping" "notification_worker" {
  event_source_arn = module.notification_queue.queue_arn
  function_name    = module.notification_worker.function_name

  # Batch configuration
  batch_size                         = 10
  maximum_batching_window_in_seconds = 5

  # Error handling
  function_response_types = ["ReportBatchItemFailures"]

  # Scaling
  scaling_config {
    maximum_concurrency = 10 # Limit concurrent executions for dev
  }
}

# Teams Events Lambda (Bot Framework interactive events handler)
module "teams_events" {
  source = "../../modules/lambda"

  function_name = "lassare-teams-events-${local.environment}"
  description   = "Teams Bot Framework events handler for Adaptive Card button clicks"
  environment   = local.environment

  # Lambda configuration
  handler                 = "src.lambdas.teams_events.lambda_handler"
  runtime                 = "python3.11"
  deployment_package_path = "${path.module}/../../../dist/teams_events.zip"

  timeout     = 30
  memory_size = 512

  # Environment variables
  environment_variables = {
    DYNAMODB_TABLE       = module.dynamodb.table_name
    PORTAL_TABLE_NAME    = "lassare-portal-${local.environment}"
    ENVIRONMENT          = local.environment
    LOG_LEVEL            = "INFO"
  }

  # IAM policies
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
        module.dynamodb.table_arn,
        "${module.dynamodb.table_arn}/index/*"
      ]
    },
    {
      sid    = "PortalTableAccess"
      effect = "Allow"
      actions = [
        "dynamodb:GetItem",
        "dynamodb:Query",
        "dynamodb:UpdateItem"
      ]
      resources = [
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}",
        "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-portal-${local.environment}/index/*"
      ]
    },
    {
      sid    = "SecretsManagerAccess"
      effect = "Allow"
      actions = [
        "secretsmanager:GetSecretValue",
        "secretsmanager:PutSecretValue"
      ]
      resources = [
        "arn:aws:secretsmanager:${var.aws_region}:*:secret:lassare/${local.environment}/teams-*"
      ]
    },
    {
      sid    = "CloudWatchMetrics"
      effect = "Allow"
      actions = [
        "cloudwatch:PutMetricData"
      ]
      resources = ["*"]
    }
  ]

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = ""

  tags = {
    Component = "teams-integration"
  }
}

# Teams Events Lambda Function URL (for Bot Framework messaging endpoint)
resource "aws_lambda_function_url" "teams_events" {
  function_name      = module.teams_events.function_name
  authorization_type = "NONE"

  cors {
    allow_origins = ["*"]
    allow_methods = ["POST"]
    allow_headers = ["Authorization", "Content-Type"]
  }
}

# ============================================================================
# API Gateway
# ============================================================================

module "api_gateway" {
  source = "../../modules/api_gateway"

  api_name        = local.api_name
  api_description = "Lassare Gateway REST API - Dev Environment"
  environment     = local.environment
  stage_name      = "dev"

  # Lambda integration
  lambda_function_name = module.api_handler.function_name
  lambda_invoke_arn    = module.api_handler.function_invoke_arn

  # Logging
  logging_level     = "INFO"
  log_retention_days = 7 # Short retention for dev
  metrics_enabled    = true

  # Throttling (lower limits for dev)
  throttling_burst_limit = 1000
  throttling_rate_limit  = 500

  # Enable X-Ray for debugging
  enable_xray_tracing = true

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = "" # Add SNS topic ARN

  # Custom domain
  custom_domain_name  = var.custom_domain_name
  acm_certificate_arn = var.acm_certificate_arn

  tags = {
    Component = "api"
  }
}

# ============================================================================
# Static Web UI (app-dev.lassare.com)
# ============================================================================

module "web_ui" {
  source = "../../modules/static_web"

  bucket_name          = "lassare-web-dev"
  domain_name          = "app-dev.lassare.com"
  acm_certificate_arn  = var.acm_certificate_arn # Uses wildcard *.lassare.com certificate
  environment          = local.environment
  distribution_comment = "Lassare Web UI - Dev Environment"

  # Cache settings
  cache_default_ttl = 300  # 5 minutes
  cache_max_ttl     = 3600 # 1 hour

  tags = {
    Component = "web-ui"
  }
}

# ============================================================================
# Asset CDN (assets-dev.lassare.com)
# ============================================================================

module "assets_cdn" {
  source = "../../modules/static_web"

  bucket_name          = "lassare-assets-dev"
  domain_name          = "assets-dev.lassare.com"
  acm_certificate_arn  = var.acm_certificate_arn # Uses wildcard *.lassare.com certificate
  environment          = local.environment
  distribution_comment = "Lassare Brand Assets CDN - Dev Environment"

  # No default root object for asset CDN
  default_root_object = ""

  # Longer cache for static assets (immutable)
  cache_min_ttl     = 0
  cache_default_ttl = 31536000  # 1 year
  cache_max_ttl     = 31536000  # 1 year

  # Enable versioning for asset history
  enable_versioning = true

  tags = {
    Component = "assets-cdn"
  }
}

# Route53 A record for app-dev.lassare.com
resource "aws_route53_record" "web_ui" {
  zone_id = "Z0805378E9ZZ8A9UBAAU" # lassare.com hosted zone
  name    = "app-dev.lassare.com"
  type    = "A"

  alias {
    name                   = module.web_ui.cloudfront_domain_name
    zone_id                = module.web_ui.cloudfront_hosted_zone_id
    evaluate_target_health = false
  }

  # DNS moved to Cloudflare
  lifecycle { ignore_changes = all }
}

# Route53 A record for assets-dev.lassare.com
resource "aws_route53_record" "assets_cdn" {
  zone_id = "Z0805378E9ZZ8A9UBAAU" # lassare.com hosted zone
  name    = "assets-dev.lassare.com"
  type    = "A"

  alias {
    name                   = module.assets_cdn.cloudfront_domain_name
    zone_id                = module.assets_cdn.cloudfront_hosted_zone_id
    evaluate_target_health = false
  }

  # DNS moved to Cloudflare
  lifecycle { ignore_changes = all }
}

# Upload decision.html to S3
resource "aws_s3_object" "decision_html" {
  bucket       = module.web_ui.bucket_id
  key          = "decision.html"
  source       = "${path.module}/../../../web-ui/decision.html"
  content_type = "text/html"
  etag         = filemd5("${path.module}/../../../web-ui/decision.html")

  # Cache control
  cache_control = "public, max-age=300"
}

# ============================================================================
# Outputs
# ============================================================================

output "api_endpoint" {
  description = "API Gateway endpoint URL"
  value       = module.api_gateway.api_endpoint
}

output "dynamodb_table_name" {
  description = "DynamoDB table name"
  value       = module.dynamodb.table_name
}

output "lambda_function_name" {
  description = "API handler Lambda function name"
  value       = module.api_handler.function_name
}

output "notification_worker_function_name" {
  description = "Notification worker Lambda function name"
  value       = module.notification_worker.function_name
}

output "notification_queue_url" {
  description = "Notification queue URL"
  value       = module.notification_queue.queue_url
}

output "notification_queue_arn" {
  description = "Notification queue ARN"
  value       = module.notification_queue.queue_arn
}

output "web_ui_url" {
  description = "Web UI URL for email approval links"
  value       = module.web_ui.website_url
}

output "web_ui_bucket" {
  description = "Web UI S3 bucket name"
  value       = module.web_ui.bucket_id
}

output "web_ui_cloudfront_id" {
  description = "Web UI CloudFront distribution ID"
  value       = module.web_ui.cloudfront_distribution_id
}

output "assets_cdn_url" {
  description = "Assets CDN URL"
  value       = module.assets_cdn.website_url
}

output "assets_cdn_bucket" {
  description = "Assets CDN S3 bucket name"
  value       = module.assets_cdn.bucket_id
}

# ============================================================================
# Observability (CloudWatch Dashboards & Alarms)
# ============================================================================

module "observability" {
  source = "../../modules/observability"

  environment       = local.environment
  alert_email       = "tech@example.com"
  create_dashboards = false # set true to create CloudWatch dashboards (~$3/dashboard/month)
}

output "alerts_sns_topic_arn" {
  description = "SNS topic ARN for CloudWatch alarm notifications"
  value       = module.observability.sns_topic_arn
}

output "assets_cdn_cloudfront_id" {
  description = "Assets CDN CloudFront distribution ID"
  value       = module.assets_cdn.cloudfront_distribution_id
}

output "teams_events_function_name" {
  description = "Teams events Lambda function name"
  value       = module.teams_events.function_name
}

output "teams_events_function_url" {
  description = "Teams events Lambda Function URL (for Bot Framework messaging endpoint)"
  value       = aws_lambda_function_url.teams_events.function_url
}
