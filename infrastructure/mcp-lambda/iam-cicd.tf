/**
 * CI/CD IAM Policy for ECR Push
 *
 * Policy needed by the GitHub Actions user to push container images to ECR.
 * After applying, attach to the existing GitHub Actions IAM user:
 *
 *   aws iam attach-user-policy \
 *     --user-name <GITHUB_ACTIONS_USER> \
 *     --policy-arn <ecr_push_policy_arn output>
 */

resource "aws_iam_policy" "ecr_push" {
  name        = "lassare-mcp-ecr-push"
  description = "Allow pushing Docker images to ECR for MCP Lambda deployments"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "GetAuthToken"
        Effect = "Allow"
        Action = [
          "ecr:GetAuthorizationToken"
        ]
        Resource = "*"
      },
      {
        Sid    = "ManageRepository"
        Effect = "Allow"
        Action = [
          "ecr:DescribeRepositories",
          "ecr:CreateRepository",
          "ecr:DeleteRepository",
          "ecr:TagResource"
        ]
        Resource = "arn:aws:ecr:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:repository/lassare-*"
      },
      {
        Sid    = "PushPullImages"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
          "ecr:PutImage",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
          "ecr:DescribeImages",
          "ecr:ListImages"
        ]
        Resource = "arn:aws:ecr:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:repository/lassare-*"
      }
    ]
  })
}

output "ecr_push_policy_arn" {
  description = "ARN of ECR push policy - attach to GitHub Actions IAM user"
  value       = aws_iam_policy.ecr_push.arn
}
