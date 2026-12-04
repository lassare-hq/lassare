# AWS SES Email Configuration for Cognito
# Provides better email delivery reliability than COGNITO_DEFAULT
# Uses domain identity since lassare.com is already verified

# Note: lassare.com domain is already verified in SES
# This allows us to send from any @lassare.com address without per-email verification
# If domain verification doesn't exist, uncomment below to verify individual email:
# resource "aws_ses_email_identity" "noreply" {
#   email = "notifications@lassare.com"
# }

# Use existing domain verification (no additional resources needed)
data "aws_ses_domain_identity" "lassare" {
  domain = "lassare.com"
}

# IAM role for Cognito to send emails via SES
resource "aws_iam_role" "cognito_ses" {
  name = "lassare-portal-cognito-ses-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "cognito-idp.amazonaws.com"
        }
        Action = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "sts:ExternalId" = "cognito-ses-${var.environment}"
          }
        }
      }
    ]
  })

  tags = {
    Name        = "lassare-portal-cognito-ses-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
  }
}

# IAM policy for Cognito to send emails via SES
resource "aws_iam_role_policy" "cognito_ses" {
  name = "cognito-ses-email-policy"
  role = aws_iam_role.cognito_ses.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "ses:SendEmail",
          "ses:SendRawEmail"
        ]
        Resource = data.aws_ses_domain_identity.lassare.arn
      }
    ]
  })
}

# Output for reference
output "ses_sender_email" {
  description = "SES sender email for Cognito (uses verified domain)"
  value       = "notifications@lassare.com"
}

output "ses_domain" {
  description = "SES verified domain"
  value       = data.aws_ses_domain_identity.lassare.domain
}
