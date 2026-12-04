# Custom Domain Configuration
custom_domain_name  = "api-dev.lassare.com"
acm_certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/a4e1b919-c90f-49a2-afd8-32b3f9462b32"

# Environment-specific URLs (already set in variables.tf, but can override)
api_gateway_url = "https://api-dev.lassare.com"
app_web_url     = "https://app-dev.lassare.com"  # Web UI for email approval links per spec.md § Base URLs
