/**
 * Lambda Functions for WebSocket Gateway
 *
 * Handlers:
 * - websocket_connect: Authenticate and store connection
 * - websocket_disconnect: Cleanup connection record
 * - websocket_default: Route messages by type (pause_for_human, ask, get_status, cancel)
 *
 * All handlers share code with core Gateway (same src/ directory).
 */

locals {
  lambda_prefix = "lassare-gateway-websocket"
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# Encryption key for decrypting Slack tokens (shared with Portal)
# Used by websocket_default for ask tool DM sending
data "aws_secretsmanager_secret" "token_encryption_key" {
  name = "lassare/${var.environment}/token-encryption-key"
}

#------------------------------------------------------------------------------
# $connect Handler
#------------------------------------------------------------------------------

resource "aws_lambda_function" "websocket_connect" {
  function_name = "${local.lambda_prefix}-connect-${var.environment}"
  description   = "WebSocket $connect handler - authenticate and store connection"
  role          = aws_iam_role.websocket_handler.arn

  filename         = var.deployment_package_path
  source_code_hash = fileexists(var.deployment_package_path) ? filebase64sha256(var.deployment_package_path) : null
  handler          = "src.lambdas.websocket_connect.handler"
  runtime          = "python3.11"
  architectures    = ["x86_64"]

  timeout     = 10  # Only DynamoDB key validation + put (no Portal API calls)
  memory_size = 256

  layers = var.lambda_layer_arn != null ? [var.lambda_layer_arn] : []

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      DYNAMODB_TABLE    = var.dynamodb_table_name
      PORTAL_TABLE_NAME = var.portal_table_name
    }
  }

  tracing_config {
    mode = "Active"
  }

  tags = merge(
    var.tags,
    {
      Name        = "${local.lambda_prefix}-connect-${var.environment}"
      Handler     = "websocket_connect"
    }
  )

  # Code is deployed via CI (update-function-code), not Terraform
  lifecycle { ignore_changes = [filename, source_code_hash] }

  depends_on = [
    aws_cloudwatch_log_group.websocket_connect,
    aws_iam_role_policy_attachment.websocket_basic
  ]
}

resource "aws_cloudwatch_log_group" "websocket_connect" {
  name              = "/aws/lambda/${local.lambda_prefix}-connect-${var.environment}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}

#------------------------------------------------------------------------------
# $disconnect Handler
#------------------------------------------------------------------------------

resource "aws_lambda_function" "websocket_disconnect" {
  function_name = "${local.lambda_prefix}-disconnect-${var.environment}"
  description   = "WebSocket $disconnect handler - cleanup connection record"
  role          = aws_iam_role.websocket_handler.arn

  filename         = var.deployment_package_path
  source_code_hash = fileexists(var.deployment_package_path) ? filebase64sha256(var.deployment_package_path) : null
  handler          = "src.lambdas.websocket_disconnect.handler"
  runtime          = "python3.11"
  architectures    = ["x86_64"]

  timeout     = 10  # Cleanup should be fast
  memory_size = 256

  layers = var.lambda_layer_arn != null ? [var.lambda_layer_arn] : []

  environment {
    variables = {
      ENVIRONMENT    = var.environment
      DYNAMODB_TABLE = var.dynamodb_table_name
    }
  }

  tracing_config {
    mode = "Active"
  }

  tags = merge(
    var.tags,
    {
      Name    = "${local.lambda_prefix}-disconnect-${var.environment}"
      Handler = "websocket_disconnect"
    }
  )

  # Code is deployed via CI (update-function-code), not Terraform
  lifecycle { ignore_changes = [filename, source_code_hash] }

  depends_on = [
    aws_cloudwatch_log_group.websocket_disconnect,
    aws_iam_role_policy_attachment.websocket_basic
  ]
}

resource "aws_cloudwatch_log_group" "websocket_disconnect" {
  name              = "/aws/lambda/${local.lambda_prefix}-disconnect-${var.environment}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}

#------------------------------------------------------------------------------
# $default Handler
#------------------------------------------------------------------------------

resource "aws_lambda_function" "websocket_default" {
  function_name = "${local.lambda_prefix}-default-${var.environment}"
  description   = "WebSocket $default handler - route messages by type"
  role          = aws_iam_role.websocket_handler.arn

  filename         = var.deployment_package_path
  source_code_hash = fileexists(var.deployment_package_path) ? filebase64sha256(var.deployment_package_path) : null
  handler          = "src.lambdas.websocket_default.handler"
  runtime          = "python3.11"
  architectures    = ["x86_64"]

  timeout     = 30  # May need to create requests
  memory_size = 512

  layers = var.lambda_layer_arn != null ? [var.lambda_layer_arn] : []

  environment {
    variables = merge(
      {
        ENVIRONMENT             = var.environment
        DYNAMODB_TABLE          = var.dynamodb_table_name
        PORTAL_TABLE_NAME       = var.portal_table_name
        SECRETS_MANAGER_PREFIX  = var.secrets_manager_prefix
        NOTIFICATION_QUEUE_URL  = var.notification_queue_url
        WEBSOCKET_ENDPOINT      = "https://${aws_apigatewayv2_api.gateway_websocket.id}.execute-api.${data.aws_region.current.name}.amazonaws.com/${var.environment}"
      },
      { TOKEN_ENCRYPTION_KEY_ARN = data.aws_secretsmanager_secret.token_encryption_key.arn },
      var.internal_secret_arn != null ? { INTERNAL_SECRET_NAME = var.internal_secret_arn } : {}
    )
  }

  tracing_config {
    mode = "Active"
  }

  tags = merge(
    var.tags,
    {
      Name    = "${local.lambda_prefix}-default-${var.environment}"
      Handler = "websocket_default"
    }
  )

  # Code is deployed via CI (update-function-code), not Terraform
  lifecycle { ignore_changes = [filename, source_code_hash] }

  depends_on = [
    aws_cloudwatch_log_group.websocket_default,
    aws_iam_role_policy_attachment.websocket_basic
  ]
}

resource "aws_cloudwatch_log_group" "websocket_default" {
  name              = "/aws/lambda/${local.lambda_prefix}-default-${var.environment}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}
