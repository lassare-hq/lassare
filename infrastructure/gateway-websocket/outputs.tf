/**
 * Outputs for WebSocket Gateway Infrastructure
 *
 * Consumed by:
 * - SDK deployments (WebSocket endpoint URL)
 * - MCP deployments (WebSocket endpoint for answer push)
 * - CI/CD pipelines
 */

#------------------------------------------------------------------------------
# API Gateway Outputs
#------------------------------------------------------------------------------

output "websocket_api_id" {
  description = "ID of the WebSocket API Gateway"
  value       = aws_apigatewayv2_api.gateway_websocket.id
}

output "websocket_api_endpoint" {
  description = "WebSocket API endpoint URL (wss://...)"
  value       = aws_apigatewayv2_stage.gateway_websocket.invoke_url
}

output "websocket_api_execution_arn" {
  description = "Execution ARN of the WebSocket API (for IAM policies)"
  value       = aws_apigatewayv2_api.gateway_websocket.execution_arn
}

output "websocket_stage_name" {
  description = "Name of the deployed stage"
  value       = aws_apigatewayv2_stage.gateway_websocket.name
}

#------------------------------------------------------------------------------
# Custom Domain Outputs
#------------------------------------------------------------------------------

output "custom_domain_name" {
  description = "Custom domain name (if configured)"
  value       = var.custom_domain_name
}

output "custom_domain_target" {
  description = "Target domain for custom domain CNAME/A record"
  value       = var.custom_domain_name != null ? aws_apigatewayv2_domain_name.gateway_websocket[0].domain_name_configuration[0].target_domain_name : null
}

output "custom_domain_zone_id" {
  description = "Hosted zone ID for custom domain A record"
  value       = var.custom_domain_name != null ? aws_apigatewayv2_domain_name.gateway_websocket[0].domain_name_configuration[0].hosted_zone_id : null
}

#------------------------------------------------------------------------------
# Lambda Function Outputs
#------------------------------------------------------------------------------

output "lambda_connect_arn" {
  description = "ARN of the $connect Lambda function"
  value       = aws_lambda_function.websocket_connect.arn
}

output "lambda_disconnect_arn" {
  description = "ARN of the $disconnect Lambda function"
  value       = aws_lambda_function.websocket_disconnect.arn
}

output "lambda_default_arn" {
  description = "ARN of the $default Lambda function"
  value       = aws_lambda_function.websocket_default.arn
}

output "lambda_role_arn" {
  description = "ARN of the Lambda execution role"
  value       = aws_iam_role.websocket_handler.arn
}

#------------------------------------------------------------------------------
# Connection Endpoint (for SDK use)
#------------------------------------------------------------------------------

output "websocket_connection_url" {
  description = "Full WebSocket connection URL for SDKs"
  value       = var.custom_domain_name != null ? "wss://${var.custom_domain_name}" : replace(aws_apigatewayv2_stage.gateway_websocket.invoke_url, "https://", "wss://")
}

output "management_endpoint" {
  description = "Management endpoint for pushing messages to connections"
  value       = "https://${aws_apigatewayv2_api.gateway_websocket.id}.execute-api.${data.aws_region.current.name}.amazonaws.com/${var.environment}"
}
