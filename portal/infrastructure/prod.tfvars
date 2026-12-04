# Production Environment Configuration
# Usage: terraform apply -var-file=prod.tfvars

environment    = "prod"
aws_region     = "us-east-1"

# GitHub repository for Amplify
github_repository_url = "https://github.com/lassare-hq/lassare"

# Lambda configurations (optimized for production)
portal_api_lambda_memory        = 1024
portal_api_lambda_timeout       = 30
cognito_trigger_lambda_memory   = 512
cognito_trigger_lambda_timeout  = 10

# Resource protection (enabled for production)
enable_deletion_protection = true

# Log retention (longer for production)
log_retention_days = 30

# Slack OAuth (T120) - same app as dev
slack_client_id = "YOUR_SLACK_CLIENT_ID"

# Cloudflare Turnstile (bot protection) - same as dev
turnstile_site_key = "YOUR_TURNSTILE_SITE_KEY"

#------------------------------------------------------------------------------
# Feature 007: Ask Launch - Amplify Apps
#------------------------------------------------------------------------------

# Custom domains (production)
# Admin notifications (signups, CloudWatch alarms)
alarm_email = "mauro@example.com"

portal_domain      = "portal.lassare.com"
website_ask_domain = "lassare.com"
portal_ask_domain  = "portal-ask.lassare.com"
