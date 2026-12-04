# API Gateway for Lassare Customer Portal Backend
# REST API with Lambda proxy integration, CORS, and request timestamp capture

resource "aws_apigatewayv2_api" "portal" {
  name          = "lassare-portal-${var.environment}"
  protocol_type = "HTTP"
  description   = "Lassare Customer Portal API - Configuration management and authentication"

  # CORS configuration
  # Include customer portal, admin portal, and Amplify domains
  cors_configuration {
    allow_origins = var.environment == "prod" ? [
      "https://portal.lassare.com",
      "https://portal-ask.lassare.com",
      "https://admin.lassare.com",
      "https://preview.lassare.com",
      "https://www.lassare.com",
      "https://lassare.com"
      ] : [
      "http://localhost:3000",
      "https://portal-${var.environment}.lassare.com",
      "https://portal-ask-${var.environment}.lassare.com", # Portal Ask mode
      "https://admin-${var.environment}.lassare.com",
      "https://www-${var.environment}.lassare.com", # Marketing site
      "https://dxxxxxxxxxxxxx.amplifyapp.com",          # Amplify default domain - main (dev only)
      "https://develop.dxxxxxxxxxxxxx.amplifyapp.com"  # Amplify default domain - develop (dev only)
    ]
    allow_methods = [
      "GET",
      "POST",
      "PUT",
      "PATCH",
      "DELETE",
      "OPTIONS"
    ]
    allow_headers = [
      "content-type",
      "authorization",
      "x-api-key",
      "x-request-id"
    ]
    expose_headers = [
      "x-request-id",
      "x-ratelimit-limit",
      "x-ratelimit-remaining",
      "x-ratelimit-reset"
    ]
    max_age = 300 # 5 minutes
  }

  tags = {
    Name        = "lassare-portal-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# API Gateway stage
resource "aws_apigatewayv2_stage" "portal" {
  api_id      = aws_apigatewayv2_api.portal.id
  name        = var.environment
  auto_deploy = true

  # Access logs
  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId               = "$context.requestId"
      ip                      = "$context.identity.sourceIp"
      requestTime             = "$context.requestTime"
      requestTimeEpoch        = "$context.requestTimeEpoch" # Critical for daily limit reset
      httpMethod              = "$context.httpMethod"
      routeKey                = "$context.routeKey"
      status                  = "$context.status"
      protocol                = "$context.protocol"
      responseLength          = "$context.responseLength"
      integrationErrorMessage = "$context.integrationErrorMessage"
    })
  }

  # Default route settings
  default_route_settings {
    throttling_burst_limit = 1000 # Requests per second burst
    throttling_rate_limit  = 100  # Steady-state rate limit
  }

  tags = {
    Name        = "lassare-portal-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Lambda integration for main API handler
resource "aws_apigatewayv2_integration" "portal_lambda" {
  api_id           = aws_apigatewayv2_api.portal.id
  integration_type = "AWS_PROXY"

  connection_type        = "INTERNET"
  integration_method     = "POST"
  integration_uri        = aws_lambda_function.portal_api.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000 # 30 seconds

  # Pass request context to Lambda (includes requestTimeEpoch)
  request_parameters = {
    "overwrite:header.x-request-time-epoch" = "$context.requestTimeEpoch"
  }
}

# Default route (catch-all)
resource "aws_apigatewayv2_route" "portal_default" {
  api_id    = aws_apigatewayv2_api.portal.id
  route_key = "$default"

  target = "integrations/${aws_apigatewayv2_integration.portal_lambda.id}"
}

# CloudWatch log group for API Gateway access logs
resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/lassare-portal-${var.environment}"
  retention_in_days = 30 # 30 days retention for dev/staging, increase for prod

  tags = {
    Name        = "lassare-portal-api-logs-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# Lambda permission for API Gateway to invoke function
resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowExecutionFromAPIGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.portal_api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.portal.execution_arn}/*/*"
}

# Outputs
output "api_gateway_url" {
  description = "API Gateway endpoint URL"
  value       = aws_apigatewayv2_stage.portal.invoke_url
}

output "api_gateway_id" {
  description = "API Gateway ID"
  value       = aws_apigatewayv2_api.portal.id
}
