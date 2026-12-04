/**
 * Lambda Function for MCP Server
 *
 * Handles MCP (Model Context Protocol) requests.
 * Provides `ask` tool only (pause_for_human removed - use SDK with callback_url).
 *
 * Architecture (2026-01):
 * - Container image with Lambda Web Adapter for true SSE streaming
 * - FastAPI + uvicorn for async SSE support
 * - Lambda Function URL with RESPONSE_STREAM mode
 * - API key authentication via Portal API
 *
 */

locals {
  function_name = "lassare-mcp-server-${var.environment}"
}

# Lambda Function (container image with Lambda Web Adapter)
resource "aws_lambda_function" "mcp_server" {
  function_name = local.function_name
  description   = "Lassare MCP Server with SSE streaming (ask tool)"
  role          = aws_iam_role.lambda.arn

  package_type  = "Image"
  image_uri     = "${var.ecr_repository_url}:${var.image_tag}"
  architectures = ["arm64"]

  # MCP requests wait for human response (can take minutes)
  timeout     = 900  # 15 minutes max (Lambda limit)
  memory_size = 512

  environment {
    variables = {
      # Lambda Web Adapter settings
      AWS_LWA_INVOKE_MODE = "RESPONSE_STREAM"
      PORT                = "8080"
      # Application settings
      ENVIRONMENT         = var.environment
      GATEWAY_WS_URL      = var.gateway_ws_url
      GATEWAY_API_URL     = var.gateway_api_url
      PORTAL_API_URL      = var.portal_api_url
      INTERNAL_SECRET_NAME = aws_secretsmanager_secret.internal_secret.name
      # Usage tracking (direct DynamoDB access to Portal table)
      PORTAL_TABLE_NAME   = var.portal_table_name
      # Origin verification (Cloudflare Worker shared secret)
      ORIGIN_VERIFY_SECRET = var.origin_verify_secret
    }
  }

  tracing_config {
    mode = "Active"
  }

  tags = merge(
    var.tags,
    {
      Name        = local.function_name
      Environment = var.environment
      Service     = "lassare-mcp-server"
      ManagedBy   = "terraform"
    }
  )

  depends_on = [
    aws_cloudwatch_log_group.lambda,
    aws_iam_role_policy_attachment.lambda_basic
  ]

  # Image URI is updated by CI/CD - ignore in Terraform
  lifecycle {
    ignore_changes = [image_uri]
  }
}

# CloudWatch Log Group
resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.function_name}"
  retention_in_days = var.environment == "prod" ? 30 : 7

  tags = var.tags
}

# IAM Role for Lambda
resource "aws_iam_role" "lambda" {
  name               = "${local.function_name}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json

  tags = var.tags
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# Basic Lambda execution policy
resource "aws_iam_role_policy_attachment" "lambda_basic" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# X-Ray tracing policy
resource "aws_iam_role_policy_attachment" "lambda_xray" {
  role       = aws_iam_role.lambda.name
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

# Secrets Manager access for Slack bot tokens and internal secret
resource "aws_iam_role_policy" "secrets_access" {
  name = "${local.function_name}-secrets-access"
  role = aws_iam_role.lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue"
        ]
        Resource = [
          aws_secretsmanager_secret.internal_secret.arn,
          "arn:aws:secretsmanager:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:secret:lassare/${var.environment}/slack-bot-token-*"
        ]
      }
    ]
  })
}

# DynamoDB access for Portal table (usage tracking)
# Only created if portal_table_name is provided
resource "aws_iam_role_policy" "dynamodb_usage" {
  count = var.portal_table_name != "" ? 1 : 0
  name  = "${local.function_name}-dynamodb-usage"
  role  = aws_iam_role.lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:UpdateItem"
        ]
        Resource = [
          "arn:aws:dynamodb:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:table/${var.portal_table_name}"
        ]
      }
    ]
  })
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

# ============================================================================
# Lambda Function URL
# ============================================================================
# Provides direct HTTP access to Lambda, bypassing API Gateway timeout limits
# Supports up to 15 minutes (Lambda max timeout)

resource "aws_lambda_function_url" "mcp_server" {
  function_name      = aws_lambda_function.mcp_server.function_name
  authorization_type = "NONE"  # Auth handled by Lambda (Bearer token)
  invoke_mode        = "RESPONSE_STREAM"  # Enable streaming for SSE progress events

  cors {
    allow_credentials = false
    allow_headers     = ["content-type", "authorization", "x-api-key", "x-origin-verify"]
    allow_methods     = ["*"]
    allow_origins     = ["*"]
    max_age           = 3600
  }
}

# Outputs
output "function_name" {
  description = "Name of the MCP Server Lambda function"
  value       = aws_lambda_function.mcp_server.function_name
}

output "function_arn" {
  description = "ARN of the MCP Server Lambda function"
  value       = aws_lambda_function.mcp_server.arn
}

output "function_invoke_arn" {
  description = "Invoke ARN of the MCP Server Lambda function"
  value       = aws_lambda_function.mcp_server.invoke_arn
}

output "role_arn" {
  description = "ARN of the Lambda execution role"
  value       = aws_iam_role.lambda.arn
}

output "function_url" {
  description = "Lambda Function URL (bypasses API Gateway timeout)"
  value       = aws_lambda_function_url.mcp_server.function_url
}
