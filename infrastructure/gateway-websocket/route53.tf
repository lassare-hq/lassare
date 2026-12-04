/**
 * Route53 DNS Configuration for WebSocket Gateway
 *
 * Domain mappings:
 * - Production: ws.lassare.com
 * - Staging: ws-staging.lassare.com
 * - Development: ws-dev.lassare.com
 */

#------------------------------------------------------------------------------
# DNS Record for Custom Domain
#------------------------------------------------------------------------------

resource "aws_route53_record" "gateway_websocket" {
  count = var.custom_domain_name != null && var.hosted_zone_id != null ? 1 : 0

  zone_id = var.hosted_zone_id
  name    = var.custom_domain_name
  type    = "A"

  alias {
    name                   = aws_apigatewayv2_domain_name.gateway_websocket[0].domain_name_configuration[0].target_domain_name
    zone_id                = aws_apigatewayv2_domain_name.gateway_websocket[0].domain_name_configuration[0].hosted_zone_id
    evaluate_target_health = false
  }

  # DNS moved to Cloudflare
  lifecycle { ignore_changes = all }
}
