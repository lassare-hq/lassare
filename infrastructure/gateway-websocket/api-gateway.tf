/**
 * WebSocket API Gateway for Gateway
 *
 * Protocol: WSS (WebSocket Secure)
 * Routes: $connect, $disconnect, $default
 * Route selection: $request.body.type
 *
 * Message types routed by $default:
 * - pause_for_human: Create approval request
 * - ask: Create question request
 * - get_status: Check request status
 * - cancel: Cancel pending request
 */

locals {
  api_name = "lassare-gateway-websocket-${var.environment}"
}

#------------------------------------------------------------------------------
# WebSocket API
#------------------------------------------------------------------------------

resource "aws_apigatewayv2_api" "gateway_websocket" {
  name                       = local.api_name
  protocol_type              = "WEBSOCKET"
  route_selection_expression = "$request.body.type"
  description                = "Lassare Gateway WebSocket API for real-time agent communication"

  tags = merge(
    var.tags,
    {
      Name        = local.api_name
      Environment = var.environment
      Service     = "lassare-gateway"
    }
  )
}

#------------------------------------------------------------------------------
# Routes
#------------------------------------------------------------------------------

# $connect route - Authentication and connection setup
resource "aws_apigatewayv2_route" "connect" {
  api_id    = aws_apigatewayv2_api.gateway_websocket.id
  route_key = "$connect"
  target    = "integrations/${aws_apigatewayv2_integration.connect.id}"
}

# $disconnect route - Cleanup on disconnect
resource "aws_apigatewayv2_route" "disconnect" {
  api_id    = aws_apigatewayv2_api.gateway_websocket.id
  route_key = "$disconnect"
  target    = "integrations/${aws_apigatewayv2_integration.disconnect.id}"
}

# $default route - Handle all message types
resource "aws_apigatewayv2_route" "default" {
  api_id    = aws_apigatewayv2_api.gateway_websocket.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.default.id}"
}

#------------------------------------------------------------------------------
# Integrations (Lambda)
#------------------------------------------------------------------------------

resource "aws_apigatewayv2_integration" "connect" {
  api_id             = aws_apigatewayv2_api.gateway_websocket.id
  integration_type   = "AWS_PROXY"
  integration_uri    = aws_lambda_function.websocket_connect.invoke_arn
  integration_method = "POST"
}

resource "aws_apigatewayv2_integration" "disconnect" {
  api_id             = aws_apigatewayv2_api.gateway_websocket.id
  integration_type   = "AWS_PROXY"
  integration_uri    = aws_lambda_function.websocket_disconnect.invoke_arn
  integration_method = "POST"
}

resource "aws_apigatewayv2_integration" "default" {
  api_id             = aws_apigatewayv2_api.gateway_websocket.id
  integration_type   = "AWS_PROXY"
  integration_uri    = aws_lambda_function.websocket_default.invoke_arn
  integration_method = "POST"
}

#------------------------------------------------------------------------------
# Stage
#------------------------------------------------------------------------------

resource "aws_apigatewayv2_stage" "gateway_websocket" {
  api_id      = aws_apigatewayv2_api.gateway_websocket.id
  name        = var.environment
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = var.throttling_burst_limit
    throttling_rate_limit  = var.throttling_rate_limit
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId      = "$context.requestId"
      connectionId   = "$context.connectionId"
      eventType      = "$context.eventType"
      routeKey       = "$context.routeKey"
      ip             = "$context.identity.sourceIp"
      requestTime    = "$context.requestTime"
      status         = "$context.status"
      errorMessage   = "$context.error.message"
      integrationErrorMessage = "$context.integrationErrorMessage"
    })
  }

  tags = var.tags
}

#------------------------------------------------------------------------------
# CloudWatch Log Group
#------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/${local.api_name}"
  retention_in_days = var.log_retention_days

  tags = var.tags
}

#------------------------------------------------------------------------------
# Lambda Permissions for API Gateway
#------------------------------------------------------------------------------

resource "aws_lambda_permission" "websocket_connect" {
  statement_id  = "AllowWebSocketConnect"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.websocket_connect.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.gateway_websocket.execution_arn}/*/$connect"
}

resource "aws_lambda_permission" "websocket_disconnect" {
  statement_id  = "AllowWebSocketDisconnect"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.websocket_disconnect.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.gateway_websocket.execution_arn}/*/$disconnect"
}

resource "aws_lambda_permission" "websocket_default" {
  statement_id  = "AllowWebSocketDefault"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.websocket_default.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.gateway_websocket.execution_arn}/*/$default"
}

#------------------------------------------------------------------------------
# Custom Domain (optional)
#------------------------------------------------------------------------------

resource "aws_apigatewayv2_domain_name" "gateway_websocket" {
  count = var.custom_domain_name != null ? 1 : 0

  domain_name = var.custom_domain_name

  domain_name_configuration {
    certificate_arn = var.acm_certificate_arn
    endpoint_type   = "REGIONAL"
    security_policy = "TLS_1_2"
  }

  tags = var.tags
}

resource "aws_apigatewayv2_api_mapping" "gateway_websocket" {
  count = var.custom_domain_name != null ? 1 : 0

  api_id      = aws_apigatewayv2_api.gateway_websocket.id
  domain_name = aws_apigatewayv2_domain_name.gateway_websocket[0].domain_name
  stage       = aws_apigatewayv2_stage.gateway_websocket.id
}
