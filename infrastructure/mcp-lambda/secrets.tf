/**
 * Secrets Manager Configuration for MCP Lambda
 *
 * Creates and manages the INTERNAL_SECRET used for service-to-service
 * authentication between MCP Lambda and Portal API.
 *
 * The same secret is used by:
 * - MCP Lambda (sends X-Internal-Secret header)
 * - Portal API (validates X-Internal-Secret header)
 */

# Generate a random internal secret for service-to-service auth
resource "random_password" "internal_secret" {
  length  = 64
  special = false  # Keep it simple for header value
}

# Store the internal secret in Secrets Manager
resource "aws_secretsmanager_secret" "internal_secret" {
  name                    = "lassare/${var.environment}/internal-secret"
  description             = "Internal secret for service-to-service authentication (MCP Lambda ↔ Portal API)"
  recovery_window_in_days = 0  # Allow immediate deletion for dev/staging

  tags = merge(
    var.tags,
    {
      Name        = "lassare-internal-secret-${var.environment}"
      Environment = var.environment
      Component   = "mcp-lambda"
      ManagedBy   = "terraform"
    }
  )
}

resource "aws_secretsmanager_secret_version" "internal_secret" {
  secret_id     = aws_secretsmanager_secret.internal_secret.id
  secret_string = random_password.internal_secret.result
}

# IAM policy for Lambda to read the internal secret
resource "aws_iam_policy" "lambda_secrets_access" {
  name        = "lassare-mcp-lambda-secrets-${var.environment}"
  description = "Allow MCP Lambda to access internal secret for Portal API auth"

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
          aws_secretsmanager_secret.internal_secret.arn
        ]
      }
    ]
  })

  tags = var.tags
}

# Attach secrets policy to Lambda execution role
resource "aws_iam_role_policy_attachment" "lambda_secrets_access" {
  role       = aws_iam_role.lambda.name
  policy_arn = aws_iam_policy.lambda_secrets_access.arn
}

# Output the secret ARN for reference by Portal infrastructure
output "internal_secret_arn" {
  description = "ARN of internal secret for service-to-service auth"
  value       = aws_secretsmanager_secret.internal_secret.arn
}

output "internal_secret_name" {
  description = "Name of internal secret in Secrets Manager"
  value       = aws_secretsmanager_secret.internal_secret.name
}
