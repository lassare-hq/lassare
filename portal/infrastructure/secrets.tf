# Secrets Manager Configuration for Portal
#
# VAPID keys for Web Push notifications.
# Keys are generated externally (scripts/setup-vapid-keys.py) and stored here.
#
# Why external generation?
# - Private keys should not be in Terraform state
# - Each environment needs unique keys
# - Keys can be rotated without Terraform changes
#
# Usage:
#   python scripts/setup-vapid-keys.py --env dev
#   python scripts/setup-vapid-keys.py --env prod

# Reference to existing VAPID secret (created by setup script)
# This data source allows us to reference the secret ARN for IAM policies
data "aws_secretsmanager_secret" "vapid_private_key" {
  name = "lassare/${var.environment}/vapid-private-key"
}

# Internal secret for service-to-service authentication (created by MCP Lambda terraform)
# This is used for MCP Lambda → Portal API communication
data "aws_secretsmanager_secret" "internal_secret" {
  name = "lassare/${var.environment}/internal-secret"
}

# Slack OAuth credentials
# Client ID is not sensitive, can be in variables
# Client secret is stored in Secrets Manager
data "aws_secretsmanager_secret" "slack_client_secret" {
  name = "lassare/${var.environment}/slack-client-secret"
}

# Encryption key for storing user OAuth tokens in DynamoDB
# Used by portal/backend/src/utils/encryption.py for AES-256-GCM
data "aws_secretsmanager_secret" "token_encryption_key" {
  name = "lassare/${var.environment}/token-encryption-key"
}

# Cloudflare Turnstile secret for bot protection on public forms (demo request, etc.)
data "aws_secretsmanager_secret" "turnstile_secret_key" {
  name = "lassare/${var.environment}/turnstile-secret-key"
}

# IAM policy for Lambda to access secrets
resource "aws_iam_policy" "lambda_vapid_access" {
  name        = "lassare-portal-lambda-vapid-${var.environment}"
  description = "Allow Portal Lambda to access secrets for Web Push, MCP auth, Slack OAuth, token encryption, and Turnstile"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "secretsmanager:GetSecretValue",
          "secretsmanager:DescribeSecret"
        ]
        Resource = [
          data.aws_secretsmanager_secret.vapid_private_key.arn,
          data.aws_secretsmanager_secret.internal_secret.arn,
          data.aws_secretsmanager_secret.slack_client_secret.arn,
          data.aws_secretsmanager_secret.token_encryption_key.arn,
          data.aws_secretsmanager_secret.turnstile_secret_key.arn
        ]
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-lambda-vapid-${var.environment}"
    Environment = var.environment
    Feature     = "portal"
    Component   = "web-push"
  }
}

# Attach policy to Lambda execution role
resource "aws_iam_role_policy_attachment" "lambda_vapid_access" {
  role       = aws_iam_role.lambda_execution.name
  policy_arn = aws_iam_policy.lambda_vapid_access.arn
}

# Output the secret ARN for reference
output "vapid_secret_arn" {
  description = "ARN of VAPID private key secret"
  value       = data.aws_secretsmanager_secret.vapid_private_key.arn
}

# Output Turnstile site key for Amplify frontend
output "turnstile_site_key" {
  description = "Cloudflare Turnstile site key (public)"
  value       = var.turnstile_site_key
}
