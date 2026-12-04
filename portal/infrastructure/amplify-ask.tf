# AWS Amplify Apps for Portal and Ask Launch (Features 002, 007)
# Creates four Amplify apps:
# 1. portal: Full-featured customer portal (Next.js SSR)
# 2. portal-ask: Portal with ASK_ONLY_MODE=true (Next.js SSR)
# 3. website-ask: Ask-focused marketing site (Astro static)
# 4. website: Full marketing site (Astro static)
#

#------------------------------------------------------------------------------
# GitHub Token for Repository Connections
# Stored in Secrets Manager: lassare/{env}/github-amplify-token
# Token needs repo scope (gh auth token works)
#------------------------------------------------------------------------------

data "aws_secretsmanager_secret_version" "github_amplify_token" {
  secret_id = "lassare/${var.environment}/github-amplify-token"
}

#------------------------------------------------------------------------------
# Portal Amplify App (Full-featured Customer Portal)
#------------------------------------------------------------------------------

resource "aws_amplify_app" "portal" {
  name         = "lassare-portal-${var.environment}"
  repository   = var.github_repository_url
  access_token = data.aws_secretsmanager_secret_version.github_amplify_token.secret_string

  # IMPORTANT: Import existing app before applying:
  #   terraform import aws_amplify_app.portal dxxxxxxxxxxxxx

  # Build settings for Next.js SSR with WEB_COMPUTE in monorepo.
  # IMPORTANT: build_spec must be set via AWS Console/CLI, NOT Terraform, because:
  # 1. Monorepo requires `applications:` wrapper with `appRoot: portal/frontend`
  # 2. Artifacts must be `baseDirectory: .next` for SSR deployment
  # 3. Terraform lifecycle ignores build_spec to prevent drift
  #
  # Working build_spec (set via CLI):
  #   version: 1
  #   applications:
  #     - appRoot: portal/frontend
  #       frontend:
  #         phases:
  #           preBuild:
  #             commands: [npm ci]
  #           build:
  #             commands: [npm run build]
  #         artifacts:
  #           baseDirectory: .next
  #           files: ['**/*']

  environment_variables = {
    NEXT_PUBLIC_API_URL                     = "https://${local.portal_api_domain}"
    NEXT_PUBLIC_COGNITO_REGION              = data.aws_region.current.name
    NEXT_PUBLIC_COGNITO_USER_POOL_ID        = aws_cognito_user_pool.portal.id
    NEXT_PUBLIC_COGNITO_USER_POOL_CLIENT_ID = aws_cognito_user_pool_client.portal_web.id
    NEXT_PUBLIC_ENVIRONMENT                 = var.environment
    NEXT_PUBLIC_TURNSTILE_SITE_KEY          = var.turnstile_site_key
    AMPLIFY_MONOREPO_APP_ROOT               = "portal/frontend"
    AMPLIFY_DIFF_DEPLOY                     = "false"
    # NO ASK_ONLY_MODE for full portal
  }

  platform = "WEB_COMPUTE"

  enable_auto_branch_creation = false
  enable_branch_auto_build    = true
  enable_branch_auto_deletion = false

  tags = {
    Name        = "lassare-portal-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }

  # Ignore Amplify-managed attributes to prevent forced replacement/drift
  lifecycle {
    ignore_changes = [iam_service_role_arn, build_spec]
  }
}

resource "aws_amplify_branch" "portal_main" {
  app_id      = aws_amplify_app.portal.id
  branch_name = "main"

  enable_auto_build = true
  framework         = "Next.js - SSR"
  stage             = var.environment == "prod" ? "PRODUCTION" : "DEVELOPMENT"

  # Enable basic auth for dev environments
  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  tags = {
    Name        = "lassare-portal-${var.environment}-main"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }

  # Ignore branch-level env vars (managed at app level, branch has manual overrides)
  lifecycle {
    ignore_changes = [environment_variables]
  }
}

# Develop branch — only for dev environment (both main and develop deploy to dev)
resource "aws_amplify_branch" "portal_develop" {
  count = var.environment == "dev" ? 1 : 0

  app_id      = aws_amplify_app.portal.id
  branch_name = "develop"

  enable_auto_build = true
  framework         = "Next.js - SSR"
  stage             = "DEVELOPMENT"

  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  tags = {
    Name        = "lassare-portal-${var.environment}-develop"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }

  lifecycle {
    ignore_changes = [environment_variables]
  }
}

# Custom domain for portal (portal-dev.lassare.com)
#
# NOTE: Direct domain associations for WEB_COMPUTE apps don't work reliably.
# Instead, custom domains are configured via the lassare.com domain association
# with subdomain prefixes (e.g., prefix "portal-dev" -> portal-dev.lassare.com).
#
# The lassare.com domain association is managed manually in AWS Console because:
# 1. Multiple Amplify apps share the same root domain with different prefixes
# 2. Amplify creates managed CloudFront distributions for each subdomain
# 3. Direct domain associations conflict with subdomain prefix approach
#
# Route53 DNS records (portal-dev.lassare.com CNAME to CloudFront) are also
# managed manually to match the Amplify-created CloudFront distributions.
#
# See docs/infrastructure/cicd.md for the working domain configuration.
#
# resource "aws_amplify_domain_association" "portal" {
#   count = var.portal_domain != "" ? 1 : 0
#
#   app_id      = aws_amplify_app.portal.id
#   domain_name = var.portal_domain
#
#   sub_domain {
#     branch_name = aws_amplify_branch.portal_main.branch_name
#     prefix      = ""
#   }
#
#   wait_for_verification = false
# }

#------------------------------------------------------------------------------
# Website-Ask Amplify App
#------------------------------------------------------------------------------

resource "aws_amplify_app" "website_ask" {
  name         = "lassare-website-ask-${var.environment}"
  repository   = var.github_repository_url
  access_token = data.aws_secretsmanager_secret_version.github_amplify_token.secret_string

  # /sitemap.xml → /sitemap-index.xml (Astro generates sitemap-index.xml, not sitemap.xml)
  custom_rule {
    source = "/sitemap.xml"
    target = "/sitemap-index.xml"
    status = "200"
  }

  # Rewrite rules for i18n - serve /en/index.html at root without redirect
  custom_rule {
    source = "/"
    target = "/en/index.html"
    status = "200"
  }

  custom_rule {
    source = "/<*>"
    target = "/<*>"
    status = "200"
  }

  # Custom 404 error page - serve /404.html for non-existent routes
  custom_rule {
    source = "/<*>"
    target = "/404.html"
    status = "404-200"
  }

  # Build settings for Astro static site
  build_spec = <<-EOT
    version: 1
    applications:
      - frontend:
          phases:
            preBuild:
              commands:
                - npm ci
            build:
              commands:
                - npm run build:no-fetch
          artifacts:
            baseDirectory: dist
            files:
              - '**/*'
          cache:
            paths:
              - node_modules/**/*
        appRoot: website-ask
  EOT

  # Environment variables for Astro static site
  environment_variables = {
    AMPLIFY_MONOREPO_APP_ROOT = "website-ask"
    PUBLIC_ENVIRONMENT        = var.environment
    PUBLIC_PORTAL_URL         = var.environment == "dev" ? "https://portal-dev.lassare.com" : "https://portal.lassare.com"
    PUBLIC_DOCS_URL           = var.environment == "dev" ? "https://github.com/lassare-hq/lassare/tree/main/agent-prompts" : "https://github.com/lassare-hq/lassare/tree/main/agent-prompts"
    PUBLIC_GITHUB_ORG         = var.environment == "dev" ? "https://github.com/lassare-hq" : "https://github.com/lassare-hq"
    SITE_URL                  = var.environment == "dev" ? "https://ask-dev.lassare.com" : "https://lassare.com"
  }

  # Platform: Static Web
  platform = "WEB"

  enable_auto_branch_creation = false
  enable_branch_auto_build    = true
  enable_branch_auto_deletion = false

  # Basic auth credentials (from Secrets Manager, set via variable)
  dynamic "auto_branch_creation_config" {
    for_each = var.amplify_basic_auth_enabled ? [1] : []
    content {
      enable_basic_auth      = true
      basic_auth_credentials = base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}")
    }
  }

  tags = {
    Name        = "lassare-website-ask-${var.environment}"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }
}

resource "aws_amplify_branch" "website_ask_main" {
  app_id      = aws_amplify_app.website_ask.id
  branch_name = "main"

  enable_auto_build = true
  framework         = "Astro"
  stage             = var.environment == "prod" ? "PRODUCTION" : "DEVELOPMENT"

  # Enable basic auth for dev environments
  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  tags = {
    Name        = "lassare-website-ask-${var.environment}-main"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }
}

# Develop branch — only for dev environment (both main and develop deploy to dev)
resource "aws_amplify_branch" "website_ask_develop" {
  count = var.environment == "dev" ? 1 : 0

  app_id      = aws_amplify_app.website_ask.id
  branch_name = "develop"

  enable_auto_build = true
  framework         = "Astro"
  stage             = "DEVELOPMENT"

  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  tags = {
    Name        = "lassare-website-ask-${var.environment}-develop"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }
}

# Custom domain for website-ask (ask-dev.lassare.com or lassare.com for prod)
#
# NOTE: Like portal apps, website-ask custom domain is configured via lassare.com
# domain association with subdomain prefix (ask-dev). Direct domain associations
# fail with CNAME conflict.
#
# Route53: ask-dev.lassare.com CNAME ds72h549pel7f.cloudfront.net
#
# resource "aws_amplify_domain_association" "website_ask" {
#   count = var.website_ask_domain != "" ? 1 : 0
#
#   app_id      = aws_amplify_app.website_ask.id
#   domain_name = var.website_ask_domain
#
#   sub_domain {
#     branch_name = aws_amplify_branch.website_ask_main.branch_name
#     prefix      = ""
#   }
#
#   wait_for_verification = false
# }

#------------------------------------------------------------------------------
# Portal-Ask-Dev Amplify App
#------------------------------------------------------------------------------

resource "aws_amplify_app" "portal_ask" {
  name         = "lassare-portal-ask-${var.environment}"
  repository   = var.github_repository_url
  access_token = data.aws_secretsmanager_secret_version.github_amplify_token.secret_string

  # Build settings for Next.js SSR with WEB_COMPUTE in monorepo.
  # IMPORTANT: build_spec must be set via AWS Console/CLI, NOT Terraform, because:
  # 1. Monorepo requires `applications:` wrapper with `appRoot: portal/frontend`
  # 2. Artifacts must be `baseDirectory: .next` for SSR deployment
  # 3. Terraform lifecycle ignores build_spec to prevent drift
  #
  # Working build_spec (set via CLI):
  #   version: 1
  #   applications:
  #     - appRoot: portal/frontend
  #       frontend:
  #         phases:
  #           preBuild:
  #             commands: [npm ci]
  #           build:
  #             commands: [npm run build]
  #         artifacts:
  #           baseDirectory: .next
  #           files: ['**/*']

  # Environment variables - same as portal but with ASK_ONLY_MODE=true
  environment_variables = {
    NEXT_PUBLIC_API_URL                     = "https://${local.portal_api_domain}"
    NEXT_PUBLIC_COGNITO_REGION              = data.aws_region.current.name
    NEXT_PUBLIC_COGNITO_USER_POOL_ID        = aws_cognito_user_pool.portal.id
    NEXT_PUBLIC_COGNITO_USER_POOL_CLIENT_ID = aws_cognito_user_pool_client.portal_web.id
    NEXT_PUBLIC_ENVIRONMENT                 = var.environment
    NEXT_PUBLIC_ASK_ONLY_MODE               = "true" # Key difference: Ask mode enabled
    NEXT_PUBLIC_TURNSTILE_SITE_KEY          = var.turnstile_site_key
    AMPLIFY_MONOREPO_APP_ROOT               = "portal/frontend"
    AMPLIFY_DIFF_DEPLOY                     = "false"
  }

  # Platform: Web Compute for Next.js SSR
  platform = "WEB_COMPUTE"

  enable_auto_branch_creation = false
  enable_branch_auto_build    = true
  enable_branch_auto_deletion = false

  tags = {
    Name        = "lassare-portal-ask-${var.environment}"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }

  # Ignore Amplify-managed attributes to prevent forced replacement/drift
  lifecycle {
    ignore_changes = [iam_service_role_arn, build_spec]
  }
}

resource "aws_amplify_branch" "portal_ask_main" {
  app_id      = aws_amplify_app.portal_ask.id
  branch_name = "main"

  enable_auto_build = true
  framework         = "Next.js - SSR"
  stage             = var.environment == "prod" ? "PRODUCTION" : "DEVELOPMENT"

  # Enable basic auth for dev environments
  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  # Branch-level env vars override app-level
  environment_variables = {
    NEXT_PUBLIC_ASK_ONLY_MODE = "true"
  }

  tags = {
    Name        = "lassare-portal-ask-${var.environment}-main"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }
}

# Develop branch — only for dev environment (both main and develop deploy to dev)
resource "aws_amplify_branch" "portal_ask_develop" {
  count = var.environment == "dev" ? 1 : 0

  app_id      = aws_amplify_app.portal_ask.id
  branch_name = "develop"

  enable_auto_build = true
  framework         = "Next.js - SSR"
  stage             = "DEVELOPMENT"

  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  environment_variables = {
    NEXT_PUBLIC_ASK_ONLY_MODE = "true"
  }

  tags = {
    Name        = "lassare-portal-ask-${var.environment}-develop"
    Environment = var.environment
    Feature     = "007-ask-launch"
    ManagedBy   = "Terraform"
  }
}

# Custom domain for portal-ask (portal-ask-dev.lassare.com)
#
# NOTE: See comment above for aws_amplify_domain_association.portal
# Custom domains are managed via lassare.com domain association with subdomain prefixes.
#
# resource "aws_amplify_domain_association" "portal_ask" {
#   count = var.portal_ask_domain != "" ? 1 : 0
#
#   app_id      = aws_amplify_app.portal_ask.id
#   domain_name = var.portal_ask_domain
#
#   sub_domain {
#     branch_name = aws_amplify_branch.portal_ask_main.branch_name
#     prefix      = ""
#   }
#
#   wait_for_verification = false
# }

#------------------------------------------------------------------------------
# Route 53 DNS Records
# Note: Uses data.aws_route53_zone.lassare from custom_domain.tf
#
# DOMAIN CONFIGURATION (WEB_COMPUTE apps):
# ========================================
# Custom domains for portal and portal-ask are configured via the lassare.com
# domain association (managed in AWS Console) with subdomain prefixes:
#
#   App: lassare-portal-dev (dxxxxxxxxxxxxx)
#   Domain: lassare.com
#   Subdomains:
#     - prefix: portal-dev -> portal-dev.lassare.com (CloudFront: dxxxxxxxxxxxxx)
#     - prefix: admin-dev -> admin-dev.lassare.com (CloudFront: dxxxxxxxxxxxxx)
#
#   App: lassare-portal-ask-dev (dxxxxxxxxxxxxx)
#   Domain: lassare.com
#   Subdomains:
#     - prefix: portal-ask-dev -> portal-ask-dev.lassare.com (CloudFront: dxxxxxxxxxxxxx)
#
#   App: lassare-website-ask-dev (dxxxxxxxxxxxxx)
#   Domain: lassare.com
#   Subdomains:
#     - prefix: ask-dev -> ask-dev.lassare.com (CloudFront: ds72h549pel7f)
#
# Route53 CNAME records (managed manually):
#   portal-dev.lassare.com CNAME dxxxxxxxxxxxxx.cloudfront.net
#   portal-ask-dev.lassare.com CNAME dxxxxxxxxxxxxx.cloudfront.net
#   admin-dev.lassare.com CNAME dxxxxxxxxxxxxx.cloudfront.net
#   ask-dev.lassare.com CNAME ds72h549pel7f.cloudfront.net
#
# NOTE: Direct domain associations and Route53 records pointing to amplifyapp.com
# don't work reliably. All custom domains use lassare.com subdomain prefixes.
#------------------------------------------------------------------------------

# DNS record for website-ask - DISABLED, managed manually via lassare.com domain association
# resource "aws_route53_record" "website_ask" {
#   count = var.website_ask_domain != "" ? 1 : 0
#
#   zone_id = data.aws_route53_zone.lassare.zone_id
#   name    = var.website_ask_domain
#   type    = "CNAME"
#   ttl     = 300
#
#   records = [aws_amplify_app.website_ask.default_domain]
# }

#------------------------------------------------------------------------------
# Website Amplify App (Feature 006 - Full Marketing Site)
# Terraform-managed replacement for manually-created lassare-website-dev
#------------------------------------------------------------------------------

resource "aws_amplify_app" "website" {
  name         = "lassare-website-tf-${var.environment}"
  repository   = var.github_repository_url
  access_token = data.aws_secretsmanager_secret_version.github_amplify_token.secret_string

  # Rewrite rules for i18n - serve /en/index.html at root without redirect
  custom_rule {
    source = "/"
    target = "/en/index.html"
    status = "200"
  }

  custom_rule {
    source = "/<*>"
    target = "/<*>"
    status = "200"
  }

  # Custom 404 error page - serve /404.html for non-existent routes
  custom_rule {
    source = "/<*>"
    target = "/404.html"
    status = "404-200"
  }

  # Build settings for Astro static site
  build_spec = <<-EOT
    version: 1
    applications:
      - frontend:
          phases:
            preBuild:
              commands:
                - npm ci
            build:
              commands:
                - npm run build
          artifacts:
            baseDirectory: dist
            files:
              - '**/*'
          cache:
            paths:
              - node_modules/**/*
        appRoot: website
  EOT

  # Environment variables for Astro static site
  environment_variables = {
    AMPLIFY_MONOREPO_APP_ROOT = "website"
    PUBLIC_ENVIRONMENT        = var.environment
    PUBLIC_PORTAL_URL         = var.environment == "dev" ? "https://portal-dev.lassare.com" : "https://portal.lassare.com"
    PUBLIC_API_URL            = var.environment == "dev" ? "https://api-website-dev.lassare.com" : "https://api-website.lassare.com"
    SITE_URL                  = var.environment == "dev" ? "https://www-dev.lassare.com" : "https://lassare.com"
  }

  # Platform: Static Web
  platform = "WEB"

  enable_auto_branch_creation = false
  enable_branch_auto_build    = true
  enable_branch_auto_deletion = false

  tags = {
    Name        = "lassare-website-tf-${var.environment}"
    Environment = var.environment
    Feature     = "006-marketing-site"
    ManagedBy   = "Terraform"
  }
}

resource "aws_amplify_branch" "website_main" {
  app_id      = aws_amplify_app.website.id
  branch_name = "main"

  enable_auto_build = true
  framework         = "Astro"
  stage             = var.environment == "prod" ? "PRODUCTION" : "DEVELOPMENT"

  # Enable basic auth for dev environments
  enable_basic_auth      = var.amplify_basic_auth_enabled
  basic_auth_credentials = var.amplify_basic_auth_enabled ? base64encode("${var.amplify_basic_auth_username}:${var.amplify_basic_auth_password}") : null

  tags = {
    Name        = "lassare-website-tf-${var.environment}-main"
    Environment = var.environment
    Feature     = "006-marketing-site"
    ManagedBy   = "Terraform"
  }
}

# Develop branch — PROD app only. Serves web.lassare.com as a password-protected
# preview of the full marketing site until it formally launches. (Unlike the
# portal/website-ask apps, whose develop branches are dev-only.)
resource "aws_amplify_branch" "website_develop" {
  count = var.environment == "prod" ? 1 : 0

  app_id      = aws_amplify_app.website.id
  branch_name = "develop"

  enable_auto_build = true
  framework         = "Astro"

  # Basic auth stays on for the preview regardless of var.amplify_basic_auth_enabled
  # (false for prod). Credentials are set out-of-band and ignored below.
  enable_basic_auth = true

  tags = {
    Name        = "lassare-website-tf-${var.environment}-develop"
    Environment = var.environment
    Feature     = "006-marketing-site"
    ManagedBy   = "Terraform"
  }

  lifecycle {
    ignore_changes = [environment_variables, basic_auth_credentials, stage]
  }
}

#------------------------------------------------------------------------------
# Outputs
#------------------------------------------------------------------------------

output "website_amplify_app_id" {
  description = "Website Amplify App ID"
  value       = aws_amplify_app.website.id
}

output "website_default_domain" {
  description = "Website Amplify default domain"
  value       = "https://main.${aws_amplify_app.website.default_domain}"
}

output "portal_amplify_app_id" {
  description = "Portal Amplify App ID (for deploy-portal.yml PORTAL_DEV_AMPLIFY_APP_ID)"
  value       = aws_amplify_app.portal.id
}

output "portal_default_domain" {
  description = "Portal Amplify default domain"
  value       = "https://main.${aws_amplify_app.portal.default_domain}"
}

output "website_ask_amplify_app_id" {
  description = "Website-Ask Amplify App ID (for deploy-website-ask.yml)"
  value       = aws_amplify_app.website_ask.id
}

output "website_ask_default_domain" {
  description = "Website-Ask Amplify default domain"
  value       = "https://main.${aws_amplify_app.website_ask.default_domain}"
}

output "portal_ask_amplify_app_id" {
  description = "Portal-Ask Amplify App ID (for deploy-portal.yml PORTAL_ASK_DEV_AMPLIFY_APP_ID)"
  value       = aws_amplify_app.portal_ask.id
}

output "portal_ask_default_domain" {
  description = "Portal-Ask Amplify default domain"
  value       = "https://main.${aws_amplify_app.portal_ask.default_domain}"
}
