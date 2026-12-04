# Development Environment Configuration
# Usage: terraform apply -var-file=dev.tfvars

environment    = "dev"
aws_region     = "us-east-1"

# GitHub repository for Amplify
github_repository_url = "https://github.com/lassare-hq/lassare"

# Lambda configurations (optimized for dev)
portal_api_lambda_memory        = 512
portal_api_lambda_timeout       = 30
cognito_trigger_lambda_memory   = 256
cognito_trigger_lambda_timeout  = 10

# Resource protection (disabled for dev)
enable_deletion_protection = false

# Log retention (shorter for dev to reduce costs)
log_retention_days = 7

# Slack OAuth (T120) - get from Slack app settings: https://api.slack.com/apps
slack_client_id = "YOUR_SLACK_CLIENT_ID"

# Cloudflare Turnstile (bot protection) - same site key as marketing site
# Get from: https://dash.cloudflare.com/ -> Turnstile -> Site Keys
turnstile_site_key = "YOUR_TURNSTILE_SITE_KEY"

#------------------------------------------------------------------------------
# Feature 007: Ask Launch - Amplify Apps (T008, T009)
#------------------------------------------------------------------------------

# Basic auth for dev Amplify apps
# Credentials fetched from lassare/dev/amplify-basic-auth secret in CI workflow
# Set via TF_VAR_amplify_basic_auth_enabled, _username, _password
# Do NOT set values here - let TF_VAR_ env vars take effect

# Custom domains (set after DNS is configured in Route 53)
# Admin notifications (signups, CloudWatch alarms)
alarm_email = "mauro@example.com"

portal_domain      = "portal-dev.lassare.com"
website_ask_domain = "ask-dev.lassare.com"
portal_ask_domain  = "portal-ask-dev.lassare.com"
