output "oidc_provider_arn" {
  description = "ARN of the GitHub Actions OIDC provider"
  value       = aws_iam_openid_connect_provider.github.arn
}

output "dev_role_arn" {
  description = "ARN of the dev deployment role"
  value       = aws_iam_role.github_actions["dev"].arn
}

output "production_role_arn" {
  description = "ARN of the production deployment role"
  value       = aws_iam_role.github_actions["production"].arn
}
