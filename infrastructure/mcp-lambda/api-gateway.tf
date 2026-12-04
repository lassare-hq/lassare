/**
 * HTTP API Gateway - REMOVED
 *
 * Previously used HTTP API Gateway for MCP Server, but removed because:
 * - HTTP API Gateway has 30-second max timeout (AWS hard limit)
 * - MCP ask tool can wait up to 15 minutes for human response
 * - 30 seconds is insufficient for real-world usage
 *
 * Current architecture uses Lambda Function URL directly:
 * - Lambda Function URL has no gateway timeout (inherits Lambda's 15 min)
 * - Trade-off: No custom domain support (uses raw AWS URL)
 *
 * Future options if custom domain needed:
 * - ALB ($20/month) - supports 66 min timeout
 * - WebSocket MCP transport (SEP-1288) - no timeout limit
 *
 */

# All API Gateway resources removed - using Lambda Function URL instead
# See infrastructure/mcp-lambda/lambda.tf for the function_url resource
