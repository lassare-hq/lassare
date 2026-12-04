# Custom Domain for Portal API Gateway
# Provides friendly URLs instead of AWS-generated endpoints
# Example: https://portal-api-dev.lassare.com instead of https://abc123.execute-api.us-east-1.amazonaws.com
#
# IMPORTANT: Domain architecture:
# - Gateway API (Feature 001): api-dev.lassare.com / api.lassare.com
# - Portal API (Feature 002): portal-api-dev.lassare.com / portal-api.lassare.com
# - Portal Frontend: portal-dev.lassare.com / portal.lassare.com
# - Admin UI: admin-dev.lassare.com / admin.lassare.com
#
# NOTE: Production uses clean domains without "-prod" suffix

locals {
  # Production uses clean domain names, other envs use suffix
  portal_api_domain  = var.environment == "prod" ? "portal-api.lassare.com" : "portal-api-${var.environment}.lassare.com"
  portal_domain      = var.environment == "prod" ? "portal.lassare.com" : "portal-${var.environment}.lassare.com"
  gateway_api_domain = var.environment == "prod" ? "api.lassare.com" : "api-${var.environment}.lassare.com"
  gateway_ws_domain  = var.environment == "prod" ? "ws.lassare.com" : "ws-${var.environment}.lassare.com"
}

# Data source for existing Route53 hosted zone
data "aws_route53_zone" "lassare" {
  name         = "lassare.com"
  private_zone = false
}

# Data source for existing wildcard ACM certificate
# Uses *.lassare.com certificate (managed externally, covers all subdomains)
data "aws_acm_certificate" "wildcard" {
  domain   = "*.lassare.com"
  statuses = ["ISSUED"]
  most_recent = true
}

# Custom domain for Portal API Gateway
resource "aws_apigatewayv2_domain_name" "portal" {
  domain_name = local.portal_api_domain

  domain_name_configuration {
    certificate_arn = data.aws_acm_certificate.wildcard.arn
    endpoint_type   = "REGIONAL"
    security_policy = "TLS_1_2"
  }

  tags = {
    Name        = "lassare-portal-api-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# API Gateway mapping to custom domain
resource "aws_apigatewayv2_api_mapping" "portal" {
  api_id      = aws_apigatewayv2_api.portal.id
  domain_name = aws_apigatewayv2_domain_name.portal.id
  stage       = aws_apigatewayv2_stage.portal.id
}

# Route53 A record pointing to API Gateway custom domain
resource "aws_route53_record" "portal_api" {
  zone_id = data.aws_route53_zone.lassare.zone_id
  name    = local.portal_api_domain
  type    = "A"

  alias {
    name                   = aws_apigatewayv2_domain_name.portal.domain_name_configuration[0].target_domain_name
    zone_id                = aws_apigatewayv2_domain_name.portal.domain_name_configuration[0].hosted_zone_id
    evaluate_target_health = false
  }

  # DNS moved to Cloudflare
  lifecycle { ignore_changes = all }
}

# Output the custom domain URL
output "portal_api_custom_domain_url" {
  description = "Custom domain URL for Portal API"
  value       = "https://${aws_apigatewayv2_domain_name.portal.domain_name}"
}
