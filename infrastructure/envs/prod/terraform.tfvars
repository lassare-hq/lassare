# Custom Domain Configuration
custom_domain_name  = "api.lassare.com"
acm_certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/a4e1b919-c90f-49a2-afd8-32b3f9462b32"

# Environment-specific URLs
api_gateway_url = "https://api.lassare.com"
app_web_url     = "https://app.lassare.com"

# Production-specific configuration
# Note: SNS topics created but not used in current terraform modules
# alarm_sns_topic_arn     = "arn:aws:sns:us-east-1:123456789012:lassare-prod-alerts"
# ses_domain_name         = "lassare.com"
# bounce_sns_topic_arn    = "arn:aws:sns:us-east-1:123456789012:lassare-prod-ses-bounces"
# complaint_sns_topic_arn = "arn:aws:sns:us-east-1:123456789012:lassare-prod-ses-complaints"
