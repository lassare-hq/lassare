# AWS Cognito User Pool for Lassare Customer Portal Authentication
# RS256 JWT tokens with custom claims (company_id, role, environment_access)

resource "aws_cognito_user_pool" "portal" {
  name = "lassare-portal-${var.environment}"

  # Username configuration - use email as username
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # Password policy (Password complexity requirements)
  password_policy {
    minimum_length                   = 8
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 7
  }

  # Custom attributes for multi-tenancy and RBAC
  schema {
    name                = "company_id"
    attribute_data_type = "String"
    mutable             = false # Immutable after user creation
    required            = false # Set via Lambda trigger during signup

    string_attribute_constraints {
      min_length = 1
      max_length = 256
    }
  }

  schema {
    name                = "role"
    attribute_data_type = "String"
    mutable             = true # Can be updated by admins
    required            = false

    string_attribute_constraints {
      min_length = 1
      max_length = 50
    }
  }

  schema {
    name                = "environment_access"
    attribute_data_type = "String"
    mutable             = true # Can be updated by admins
    required            = false

    string_attribute_constraints {
      min_length = 1
      max_length = 256 # JSON array: ["staging", "production"]
    }
  }

  # Email verification and password reset configuration
  # Note: Uses full HTML document with body background for consistent viewport rendering
  # Lambda trigger (cognito_custom_message) normally overrides this template
  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"

    # Email verification code (signup) - Fallback if Lambda fails
    email_subject = "Verify your Lassare account"
    email_message = <<-EOT
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin: 0; padding: 0; background-color: #f5f5f5; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;">
<div style="max-width: 600px; margin: 0 auto; padding: 20px 20px 40px 20px;">
  <div style="background: linear-gradient(90deg, #D64025 0%, #B8351E 100%); color: white; padding: 40px 30px; text-align: center; border-radius: 8px 8px 0 0;">
    <img src="https://assets-dev.lassare.com/logos/lassare-wordmark-white-nopadding-1200w.png" alt="Lassare" style="max-width: 200px; height: auto; margin-bottom: 20px; display: block; margin-left: auto; margin-right: auto;" />
    <h1 style="margin: 0; font-size: 28px; font-weight: 500; color: white;">Verify Your Email</h1>
  </div>
  <div style="background: #ffffff; padding: 40px 30px; border: 1px solid #e8e8e8; border-top: none; border-bottom: none;">
    <p style="font-size: 16px; color: #262626; margin: 0 0 20px 0; line-height: 1.6;">Thanks for signing up for Lassare! Please use the verification code below to complete your registration:</p>
    <div style="background: #f0f5ff; border: 2px solid #1890ff; padding: 30px 20px; margin: 30px 0; text-align: center; border-radius: 6px;">
      <p style="margin: 0 0 10px 0; font-size: 14px; color: #595959;">Your verification code:</p>
      <p style="margin: 0; font-size: 36px; font-weight: 700; color: #1890ff; letter-spacing: 6px; font-family: 'Courier New', Courier, monospace;">{####}</p>
    </div>
    <p style="font-size: 14px; color: #595959; margin: 20px 0 0 0; line-height: 1.6;">This code will expire in <strong>24 hours</strong>.</p>
    <p style="font-size: 13px; color: #8c8c8c; margin: 30px 0 0 0; line-height: 1.6;">If you didn't create a Lassare account, you can safely ignore this email.</p>
  </div>
  <div style="background: #fafafa; text-align: center; padding: 30px; border: 1px solid #e8e8e8; border-top: none; border-radius: 0 0 8px 8px; color: #8c8c8c; font-size: 12px;">
    <p style="margin: 0 0 15px 0; font-weight: 500;">Lassare Customer Portal</p>
    <p style="margin: 0;">
      <a href="https://portal-dev.lassare.com" style="color: #1890ff; text-decoration: none;">Visit Portal</a> &bull;
      <a href="https://docs.lassare.com" style="color: #1890ff; text-decoration: none;">Documentation</a> &bull;
      <a href="mailto:support@lassare.com" style="color: #1890ff; text-decoration: none;">Support</a>
    </p>
    <p style="margin: 15px 0 0 0; font-size: 11px; color: #bfbfbf;">This is an automated message. Please do not reply directly to this email.</p>
  </div>
</div>
</body>
</html>
EOT

    # Email verification by link (not used, but required)
    email_subject_by_link = "Verify your Lassare account"
    email_message_by_link = "Click the link to verify: {##Verify Email##}"
  }

  # SES email configuration for better delivery reliability
  # Uses verified lassare.com domain (no per-email verification needed)
  email_configuration {
    email_sending_account  = "DEVELOPER"
    source_arn             = data.aws_ses_domain_identity.lassare.arn
    from_email_address     = "Lassare <notifications@lassare.com>"
    reply_to_email_address = "support@lassare.com"
  }

  # Account recovery
  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # Set allow_admin_create_user_only = true to disable public self-signup.
  admin_create_user_config {
    allow_admin_create_user_only = false
  }

  # User pool deletion protection (AWS-level protection)
  deletion_protection = var.environment == "prod" ? "ACTIVE" : "INACTIVE"

  # CRITICAL: Prevent Terraform from destroying user pool (and all users!)
  # This protects against accidental `terraform destroy` or schema changes that
  # would force pool recreation. For dev teardown, temporarily set to false.
  lifecycle {
    prevent_destroy = true
  }

  # MFA configuration (optional for customers - can enable TOTP in their profile)
  # Add company-level "Enforce MFA" setting for enterprise compliance
  mfa_configuration = "OPTIONAL"

  # Enable TOTP MFA (authenticator apps: Google Authenticator, Authy, 1Password, etc.)
  software_token_mfa_configuration {
    enabled = true
  }

  # Lambda triggers (configured separately)
  lambda_config {
    pre_sign_up           = aws_lambda_function.cognito_pre_signup.arn
    post_confirmation     = aws_lambda_function.cognito_post_confirmation.arn
    pre_token_generation  = aws_lambda_function.cognito_pre_token_generation.arn
    custom_message        = aws_lambda_function.cognito_custom_message.arn  # Branded email templates
  }

  tags = {
    Name        = "lassare-portal-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }

  # Ensure SES domain data is available and IAM role is created
  depends_on = [
    aws_iam_role_policy.cognito_ses
  ]
}

# Cognito User Pool Client for frontend application
resource "aws_cognito_user_pool_client" "portal_web" {
  name         = "lassare-portal-web-${var.environment}"
  user_pool_id = aws_cognito_user_pool.portal.id

  # OAuth 2.0 configuration
  generate_secret                      = false # Public client (Next.js frontend)
  refresh_token_validity               = 7     # 7 days (Refresh token rotation)
  access_token_validity                = 60    # 60 minutes
  id_token_validity                    = 60    # 60 minutes
  token_validity_units {
    refresh_token = "days"
    access_token  = "minutes"
    id_token      = "minutes"
  }

  # Explicit auth flows (for username/password authentication)
  explicit_auth_flows = [
    "ALLOW_USER_PASSWORD_AUTH",
    "ALLOW_ADMIN_USER_PASSWORD_AUTH",  # Required for AdminInitiateAuth (invitation auto-login)
    "ALLOW_REFRESH_TOKEN_AUTH"
  ]

  # Allowed OAuth flows
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code", "implicit"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]

  # Callback URLs (update with actual domains)
  callback_urls = var.environment == "dev" ? [
    "http://localhost:3000/auth/callback",
    "https://portal-${var.environment}.lassare.com/auth/callback",
    "https://develop.dxxxxxxxxxxxxx.amplifyapp.com/auth/callback"
    ] : [
    "http://localhost:3000/auth/callback",
    "https://portal-${var.environment}.lassare.com/auth/callback"
  ]

  logout_urls = var.environment == "dev" ? [
    "http://localhost:3000",
    "https://portal-${var.environment}.lassare.com",
    "https://develop.dxxxxxxxxxxxxx.amplifyapp.com"
    ] : [
    "http://localhost:3000",
    "https://portal-${var.environment}.lassare.com"
  ]

  # Prevent user existence errors for security
  prevent_user_existence_errors = "ENABLED"

  # Read and write attributes
  read_attributes = [
    "email",
    "email_verified",
    "custom:company_id",
    "custom:role",
    "custom:environment_access"
  ]

  write_attributes = [
    "email"
  ]
}

# Lambda permission for pre-signup trigger
resource "aws_lambda_permission" "cognito_pre_signup" {
  statement_id  = "AllowExecutionFromCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_pre_signup.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.portal.arn
}

# Lambda permission for post-confirmation trigger
resource "aws_lambda_permission" "cognito_post_confirmation" {
  statement_id  = "AllowExecutionFromCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_post_confirmation.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.portal.arn
}

# Lambda permission for pre-token generation trigger
resource "aws_lambda_permission" "cognito_pre_token_generation" {
  statement_id  = "AllowExecutionFromCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_pre_token_generation.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.portal.arn
}

# Lambda permission for custom message trigger
resource "aws_lambda_permission" "cognito_custom_message" {
  statement_id  = "AllowExecutionFromCognito"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cognito_custom_message.function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.portal.arn
}

# Outputs for Lambda environment variables and frontend configuration
output "cognito_user_pool_id" {
  description = "Cognito User Pool ID"
  value       = aws_cognito_user_pool.portal.id
}

output "cognito_user_pool_arn" {
  description = "Cognito User Pool ARN"
  value       = aws_cognito_user_pool.portal.arn
}

output "cognito_client_id" {
  description = "Cognito User Pool Client ID for frontend"
  value       = aws_cognito_user_pool_client.portal_web.id
}

output "cognito_issuer_url" {
  description = "Cognito JWT issuer URL for token validation"
  value       = "https://cognito-idp.${data.aws_region.current.name}.amazonaws.com/${aws_cognito_user_pool.portal.id}"
}

# Data source for current AWS region
data "aws_region" "current" {}
