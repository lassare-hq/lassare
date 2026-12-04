# Admin Cognito User Pool
#
# Separate user pool for Lassare staff to access admin backoffice.
# Admin authentication with RBAC (viewer/operator/superadmin)
#
# Security:
# - Email-only authentication (no phone numbers)
# - Password policy: Min 8 chars, requires uppercase, lowercase, number, special char
# - Only @lassare.com and @stooj.co emails allowed (enforced in API)
# - JWT tokens contain admin roles via Cognito groups
# - Separate from customer portal (different user pool)

# Admin Cognito User Pool
resource "aws_cognito_user_pool" "admin" {
  name = "lassare-admin-${var.environment}"

  # Username configuration (email as username)
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # Password policy (strong passwords for admin access)
  password_policy {
    minimum_length                   = 8
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = true
    temporary_password_validity_days = 7
  }

  # Account recovery (email only)
  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # User attributes (email is required)
  schema {
    name                = "email"
    attribute_data_type = "String"
    required            = true
    mutable             = true

    string_attribute_constraints {
      min_length = 5
      max_length = 320
    }
  }

  # Email verification (plain text for simplicity - admin staff only)
  email_configuration {
    email_sending_account = "COGNITO_DEFAULT"
  }

  # Admin user creation settings
  admin_create_user_config {
    allow_admin_create_user_only = true # Only superadmins can create admin users
    invite_message_template {
      email_subject = "Your Lassare Admin Account"
      email_message = "Welcome to the Lassare Admin Portal. Your username is {username} and temporary password is {####}. Please sign in and change your password immediately."
      sms_message   = "Your Lassare Admin username is {username} and temporary password is {####}"
    }
  }

  # User pool deletion protection (ACTIVE for prod, INACTIVE for dev)
  deletion_protection = var.environment == "prod" ? "ACTIVE" : "INACTIVE"

  # CRITICAL: Prevent Terraform from destroying user pool (and all admin users!)
  # This protects against accidental `terraform destroy` or schema changes that
  # would force pool recreation. For dev teardown, temporarily set to false.
  lifecycle {
    prevent_destroy = true
  }

  # MFA configuration (REQUIRED for admin access - all Lassare staff must use TOTP)
  # Industry best practice for privileged access to customer data
  mfa_configuration = "ON"

  # Enable TOTP MFA (authenticator apps: Google Authenticator, Authy, 1Password, etc.)
  # More secure than SMS (no SIM swapping attacks), works offline, free
  software_token_mfa_configuration {
    enabled = true
  }

  tags = {
    Name        = "lassare-admin-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    Purpose     = "Admin backoffice authentication"
    ManagedBy   = "Terraform"
  }
}

# Admin User Pool Client (for admin login)
resource "aws_cognito_user_pool_client" "admin_web" {
  name         = "lassare-admin-web-${var.environment}"
  user_pool_id = aws_cognito_user_pool.admin.id

  # Token validity periods
  # - Short-lived access tokens (60 min) limit damage if stolen
  # - Longer refresh tokens (7 days) allow seamless UX without constant MFA
  # - MFA still required on fresh login (after refresh expires or new device)
  id_token_validity      = 60  # 60 minutes
  access_token_validity  = 60  # 60 minutes
  refresh_token_validity = 7   # 7 days (was 1 day - too aggressive for admin UX)

  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "days"
  }

  # Auth flows (ALLOW_ADMIN_USER_PASSWORD_AUTH for username/password login)
  # Note: ADMIN_NO_SRP_AUTH is deprecated, use ALLOW_ADMIN_USER_PASSWORD_AUTH instead
  explicit_auth_flows = [
    "ALLOW_ADMIN_USER_PASSWORD_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  # Prevent user existence errors (don't reveal if user exists)
  prevent_user_existence_errors = "ENABLED"

  # Read/write attributes
  read_attributes = [
    "email",
    "email_verified",
  ]

  write_attributes = [
    "email",
  ]
}

# Cognito Groups (Admin Roles)
# Admin RBAC - viewer, operator, superadmin

resource "aws_cognito_user_group" "admin_viewer" {
  name         = "viewer"
  user_pool_id = aws_cognito_user_pool.admin.id
  description  = "Read-only access to admin backoffice (view companies, webhooks, audit logs)"
  precedence   = 3
}

resource "aws_cognito_user_group" "admin_operator" {
  name         = "operator"
  user_pool_id = aws_cognito_user_pool.admin.id
  description  = "Standard admin access (can suspend companies, adjust limits, retry webhooks)"
  precedence   = 2
}

resource "aws_cognito_user_group" "admin_superadmin" {
  name         = "superadmin"
  user_pool_id = aws_cognito_user_pool.admin.id
  description  = "Full admin access (can create admin users, modify all settings)"
  precedence   = 1
}

# Outputs (used by Lambda environment variables)
output "admin_user_pool_id" {
  description = "Admin Cognito User Pool ID (for ADMIN_USER_POOL_ID env var)"
  value       = aws_cognito_user_pool.admin.id
}

output "admin_user_pool_arn" {
  description = "Admin Cognito User Pool ARN"
  value       = aws_cognito_user_pool.admin.arn
}

output "admin_client_id" {
  description = "Admin User Pool Client ID (for ADMIN_CLIENT_ID env var)"
  value       = aws_cognito_user_pool_client.admin_web.id
}

output "admin_user_pool_endpoint" {
  description = "Admin Cognito User Pool endpoint"
  value       = aws_cognito_user_pool.admin.endpoint
}
