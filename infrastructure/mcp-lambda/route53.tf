/**
 * Route53 DNS Records - REMOVED
 *
 * Route53 records were removed along with HTTP API Gateway.
 * Lambda Function URL is used directly (no custom domain).
 *
 * See: api-gateway.tf for architecture rationale
 *
 */

# All Route53 records removed - using Lambda Function URL directly
# No DNS records needed since Function URL provides its own HTTPS endpoint
