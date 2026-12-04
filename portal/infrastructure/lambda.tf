# Lambda Functions for Portal Backend

# IAM role for Lambda execution
resource "aws_iam_role" "lambda_execution" {
  name = "lassare-portal-lambda-execution-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-execution-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Attach basic Lambda execution policy
resource "aws_iam_role_policy_attachment" "lambda_basic_execution" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Policy for DynamoDB access
resource "aws_iam_policy" "lambda_dynamodb" {
  name        = "lassare-portal-lambda-dynamodb-${var.environment}"
  description = "Allow Lambda functions to access Portal DynamoDB table"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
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
          aws_dynamodb_table.portal.arn,
          "${aws_dynamodb_table.portal.arn}/index/*"
        ]
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-dynamodb-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_dynamodb" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_dynamodb.arn
}

# Policy for Gateway DynamoDB access
# Portal reads audit entries and writes channel configs/Slack auth/webhook delivery logs to Gateway's lassare-main-{env} table
resource "aws_iam_policy" "lambda_gateway_dynamodb" {
  name        = "lassare-portal-lambda-gateway-dynamodb-${var.environment}"
  description = "Allow Portal Lambda to read/write to Gateway DynamoDB table for channel configs, Slack auth sync, audit logs, and webhook delivery logs"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadAuditLogs"
        Effect = "Allow"
        Action = [
          "dynamodb:Scan",
          "dynamodb:Query",
          "dynamodb:GetItem"
        ]
        Resource = [
          "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-main-${var.environment}",
          "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-main-${var.environment}/index/*"
        ]
      },
      {
        Sid    = "WriteChannelConfigsSlackAuthWebhookLogsAndRequests"
        Effect = "Allow"
        Action = [
          "dynamodb:PutItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem",
          "dynamodb:BatchWriteItem"
        ]
        Resource = [
          "arn:aws:dynamodb:${var.aws_region}:${data.aws_caller_identity.current.account_id}:table/lassare-main-${var.environment}"
        ]
        Condition = {
          "ForAllValues:StringLike" = {
            # Added REQ#* for admin cancel/retry operations
            "dynamodb:LeadingKeys" = ["PROJECT#*", "SLACK#*", "WEBHOOK#*", "REQ#*"]
          }
        }
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-gateway-dynamodb-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_gateway_dynamodb" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_gateway_dynamodb.arn
}

# Policy for Cognito user management
resource "aws_iam_policy" "lambda_cognito" {
  name        = "lassare-portal-lambda-cognito-${var.environment}"
  description = "Allow Lambda functions to manage Cognito users and attributes"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminGetUser",
          "cognito-idp:AdminUpdateUserAttributes",
          "cognito-idp:AdminInitiateAuth",
          "cognito-idp:AdminRespondToAuthChallenge",
          "cognito-idp:AdminCreateUser",
          "cognito-idp:AdminSetUserPassword",
          "cognito-idp:AdminDeleteUser",
          "cognito-idp:AdminAddUserToGroup",
          "cognito-idp:GlobalSignOut",
          "cognito-idp:AssociateSoftwareToken",
          "cognito-idp:VerifySoftwareToken",
          "cognito-idp:AdminSetUserMFAPreference",
          "cognito-idp:SetUserMFAPreference"
        ]
        Resource = [
          aws_cognito_user_pool.portal.arn,
          aws_cognito_user_pool.admin.arn
        ]
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-cognito-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_cognito" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_cognito.arn
}

# Policy for SES email sending and domain management
resource "aws_iam_policy" "lambda_ses" {
  name        = "lassare-portal-lambda-ses-${var.environment}"
  description = "Allow Lambda functions to send emails and manage custom domains via SES"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          # Email sending
          "ses:SendEmail",
          "ses:SendRawEmail",
          # Custom domain management (Feature 005)
          "ses:VerifyDomainIdentity",
          "ses:VerifyDomainDkim",
          "ses:GetIdentityVerificationAttributes",
          "ses:GetIdentityDkimAttributes",
          "ses:DeleteIdentity",
          "ses:SetIdentityDkimEnabled"
        ]
        Resource = "*"
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-ses-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_ses" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_ses.arn
}

# Policy for Secrets Manager access
# Portal Lambda needs to read Slack bot tokens stored by Gateway during OAuth flow
resource "aws_iam_policy" "lambda_secrets_manager" {
  name        = "lassare-portal-lambda-secrets-manager-${var.environment}"
  description = "Allow Portal Lambda to read Slack bot tokens from Secrets Manager"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ReadSlackBotTokens"
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue"
        ]
        Resource = [
          "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:lassare/${var.environment}/slack-bot-token-*",
          "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:lassare/${var.environment}/slack/*"
        ]
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-secrets-manager-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_secrets_manager" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_secrets_manager.arn
}

# Policy for SNS admin notifications (signups)
resource "aws_iam_policy" "lambda_sns_admin_notifications" {
  name        = "lassare-portal-lambda-sns-admin-notifications-${var.environment}"
  description = "Allow Lambda functions to publish admin notifications to SNS"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sns:Publish"]
        Resource = [aws_sns_topic.admin_notifications.arn]
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-sns-admin-notifications-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_sns_admin_notifications" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_sns_admin_notifications.arn
}

# ========================================================================
# Main Portal API Lambda
# ========================================================================

resource "aws_lambda_function" "portal_api" {
  function_name = "lassare-portal-api-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "portal.backend.src.main.lambda_handler"
  runtime       = "python3.11"
  timeout       = var.portal_api_lambda_timeout
  memory_size   = var.portal_api_lambda_memory

  # Placeholder code (will be updated via CI/CD or SAM)
  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT          = var.environment
      AWS_REGION_NAME      = var.aws_region
      PORTAL_TABLE_NAME    = aws_dynamodb_table.portal.name
      GATEWAY_TABLE_NAME   = "lassare-main-${var.environment}"
      COGNITO_USER_POOL_ID = aws_cognito_user_pool.portal.id
      COGNITO_CLIENT_ID    = aws_cognito_user_pool_client.portal_web.id

      # Admin Cognito
      ADMIN_USER_POOL_ID = aws_cognito_user_pool.admin.id
      ADMIN_CLIENT_ID    = aws_cognito_user_pool_client.admin_web.id
      ADMIN_REGION       = var.aws_region

      LOG_LEVEL       = "INFO"
      WEBHOOK_DLQ_URL = aws_sqs_queue.webhook_dlq.url

      # MCP Server URL (varies by environment)
      LAMBDA_MCP_URL = var.environment == "prod" ? "https://mcp.lassare.com" : "https://mcp-${var.environment}.lassare.com"

      # Internal secret for MCP Lambda → Portal API authentication
      INTERNAL_SECRET_NAME = data.aws_secretsmanager_secret.internal_secret.name

      # Slack OAuth for ask tool
      SLACK_CLIENT_ID          = var.slack_client_id
      SLACK_CLIENT_SECRET_ARN  = data.aws_secretsmanager_secret.slack_client_secret.arn
      TOKEN_ENCRYPTION_KEY_ARN = data.aws_secretsmanager_secret.token_encryption_key.arn

      # Portal URLs (uses locals from custom_domain.tf)
      PORTAL_API_URL = "https://${local.portal_api_domain}"
      PORTAL_URL     = "https://${local.portal_domain}"

      # Gateway URLs
      GATEWAY_API_URL = "https://${local.gateway_api_domain}"
      GATEWAY_WS_URL  = "wss://${local.gateway_ws_domain}"

      # Cloudflare Turnstile (bot protection for public forms)
      TURNSTILE_SECRET_KEY_ARN = data.aws_secretsmanager_secret.turnstile_secret_key.arn

      # Admin notifications (signups)
      ADMIN_SNS_TOPIC_ARN = aws_sns_topic.admin_notifications.arn
    }
  }

  tags = {
    Name        = "lassare-portal-api-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CloudWatch log group for Portal API Lambda
resource "aws_cloudwatch_log_group" "portal_api" {
  name              = "/aws/lambda/${aws_lambda_function.portal_api.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "portal-api-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# ========================================================================
# Cognito Trigger Lambdas
# ========================================================================

# Pre-signup trigger (creates Company record)
resource "aws_lambda_function" "cognito_pre_signup" {
  function_name = "lassare-portal-cognito-pre-signup-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "index.handler"
  runtime       = "python3.11"
  timeout       = var.cognito_trigger_lambda_timeout
  memory_size   = var.cognito_trigger_lambda_memory

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      PORTAL_TABLE_NAME = aws_dynamodb_table.portal.name
    }
  }

  tags = {
    Name        = "cognito-pre-signup-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Post-confirmation trigger (sends welcome email)
resource "aws_lambda_function" "cognito_post_confirmation" {
  function_name = "lassare-portal-cognito-post-confirmation-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "index.handler"
  runtime       = "python3.11"
  timeout       = var.cognito_trigger_lambda_timeout
  memory_size   = var.cognito_trigger_lambda_memory

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      PORTAL_TABLE_NAME = aws_dynamodb_table.portal.name
      # Welcome email configuration
      PORTAL_URL         = "https://${local.portal_domain}"
      CDN_BASE_URL       = var.environment == "prod" ? "https://assets.lassare.com" : "https://assets-dev.lassare.com"
      SES_SENDER_EMAIL   = "Lassare <notifications@lassare.com>"
      SES_REGION         = "us-east-1"
      WELCOME_EMAIL_MODE = "ask" # "ask" for simplified, "portal" for full product - change when launching full product
      # Admin notifications (signups)
      ADMIN_SNS_TOPIC_ARN = aws_sns_topic.admin_notifications.arn
    }
  }

  tags = {
    Name        = "cognito-post-confirmation-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Pre-token generation trigger (adds custom JWT claims)
resource "aws_lambda_function" "cognito_pre_token_generation" {
  function_name = "lassare-portal-cognito-pre-token-generation-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "index.handler"
  runtime       = "python3.11"
  timeout       = var.cognito_trigger_lambda_timeout
  memory_size   = var.cognito_trigger_lambda_memory

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT       = var.environment
      PORTAL_TABLE_NAME = aws_dynamodb_table.portal.name
    }
  }

  tags = {
    Name        = "cognito-pre-token-generation-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CloudWatch log groups for Cognito triggers
resource "aws_cloudwatch_log_group" "cognito_pre_signup" {
  name              = "/aws/lambda/${aws_lambda_function.cognito_pre_signup.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "cognito-pre-signup-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_log_group" "cognito_post_confirmation" {
  name              = "/aws/lambda/${aws_lambda_function.cognito_post_confirmation.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "cognito-post-confirmation-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_log_group" "cognito_pre_token_generation" {
  name              = "/aws/lambda/${aws_lambda_function.cognito_pre_token_generation.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "cognito-pre-token-generation-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# CustomMessage trigger (customizes Cognito email templates)
resource "aws_lambda_function" "cognito_custom_message" {
  function_name = "lassare-portal-cognito-custom-message-${var.environment}"
  role          = aws_iam_role.lambda_execution.arn
  handler       = "index.handler"
  runtime       = "python3.11"
  timeout       = var.cognito_trigger_lambda_timeout
  memory_size   = var.cognito_trigger_lambda_memory

  filename         = "${path.module}/lambda_placeholder.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_placeholder.zip")

  environment {
    variables = {
      ENVIRONMENT  = var.environment
      CDN_BASE_URL = var.environment == "prod" ? "https://assets.lassare.com" : "https://assets-dev.lassare.com"
      PORTAL_URL   = "https://${local.portal_domain}"
    }
  }

  tags = {
    Name        = "cognito-custom-message-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_log_group" "cognito_custom_message" {
  name              = "/aws/lambda/${aws_lambda_function.cognito_custom_message.function_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "cognito-custom-message-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Outputs
output "portal_api_lambda_arn" {
  description = "Portal API Lambda function ARN"
  value       = aws_lambda_function.portal_api.arn
}

output "portal_api_lambda_name" {
  description = "Portal API Lambda function name"
  value       = aws_lambda_function.portal_api.function_name
}
