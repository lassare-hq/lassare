/**
 * IAM Roles and Policies for WebSocket Gateway
 *
 * Permissions:
 * - execute-api:ManageConnections - Push messages to WebSocket clients
 * - dynamodb:* - Read/write request and connection data
 * - secretsmanager:GetSecretValue - API key validation
 * - logs:* - CloudWatch logging
 * - xray:* - X-Ray tracing
 * - cloudwatch:PutMetricData - CloudWatch metrics
 */

#------------------------------------------------------------------------------
# Lambda Execution Role
#------------------------------------------------------------------------------

resource "aws_iam_role" "websocket_handler" {
  name               = "${local.lambda_prefix}-handler-${var.environment}"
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

#------------------------------------------------------------------------------
# Managed Policy Attachments
#------------------------------------------------------------------------------

# Basic Lambda execution (CloudWatch Logs)
resource "aws_iam_role_policy_attachment" "websocket_basic" {
  role       = aws_iam_role.websocket_handler.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# X-Ray tracing
resource "aws_iam_role_policy_attachment" "websocket_xray" {
  role       = aws_iam_role.websocket_handler.name
  policy_arn = "arn:aws:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

#------------------------------------------------------------------------------
# Custom Policies
#------------------------------------------------------------------------------

# WebSocket Management API - Push messages to connections
resource "aws_iam_role_policy" "websocket_management" {
  name = "${local.lambda_prefix}-websocket-management-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ManageWebSocketConnections"
        Effect = "Allow"
        Action = [
          "execute-api:ManageConnections"
        ]
        Resource = "${aws_apigatewayv2_api.gateway_websocket.execution_arn}/*"
      }
    ]
  })
}

# DynamoDB access for request and connection data
resource "aws_iam_role_policy" "dynamodb_access" {
  name = "${local.lambda_prefix}-dynamodb-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "DynamoDBTableAccess"
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem",
          "dynamodb:Query",
          "dynamodb:Scan"
        ]
        Resource = [
          var.dynamodb_table_arn,
          "${var.dynamodb_table_arn}/index/*"
        ]
      }
    ]
  })
}

# Portal DynamoDB access for API key validation
resource "aws_iam_role_policy" "portal_dynamodb_access" {
  count = var.portal_table_arn != null ? 1 : 0

  name = "${local.lambda_prefix}-portal-dynamodb-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "PortalTableAccess"
        Effect = "Allow"
        Action = [
          "dynamodb:Query",
          "dynamodb:GetItem",
          "dynamodb:UpdateItem"
        ]
        Resource = [
          var.portal_table_arn,
          "${var.portal_table_arn}/index/GSI1"
        ]
      }
    ]
  })
}

# Secrets Manager access for API key validation
resource "aws_iam_role_policy" "secrets_access" {
  name = "${local.lambda_prefix}-secrets-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SecretsManagerRead"
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue"
        ]
        Resource = [
          "arn:aws:secretsmanager:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:secret:${var.secrets_manager_prefix}/*"
        ]
      }
    ]
  })
}

# CloudWatch Metrics - Emit custom metrics
resource "aws_iam_role_policy" "cloudwatch_metrics" {
  name = "${local.lambda_prefix}-cloudwatch-metrics-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudWatchPutMetrics"
        Effect = "Allow"
        Action = [
          "cloudwatch:PutMetricData"
        ]
        Resource = "*"
      }
    ]
  })
}

# SQS access for notification queue
resource "aws_iam_role_policy" "sqs_access" {
  name = "${local.lambda_prefix}-sqs-${var.environment}"
  role = aws_iam_role.websocket_handler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SQSSendMessage"
        Effect = "Allow"
        Action = [
          "sqs:SendMessage"
        ]
        Resource = [
          "arn:aws:sqs:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:lassare-notifications-${var.environment}"
        ]
      }
    ]
  })
}
