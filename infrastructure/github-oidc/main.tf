terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# ===========================================================================
# GitHub Actions OIDC Provider
# ===========================================================================

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["ffffffffffffffffffffffffffffffffffffffff"]

  tags = {
    ManagedBy = "terraform"
    Purpose   = "GitHub Actions OIDC"
  }
}

# ===========================================================================
# IAM Roles — one per GitHub Environment (dev, production)
# ===========================================================================

locals {
  environments = ["dev", "production"]
}

data "aws_iam_policy_document" "github_assume_role" {
  for_each = toset(local.environments)

  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repo}:environment:${each.key}"]
    }
  }
}

resource "aws_iam_role" "github_actions" {
  for_each = toset(local.environments)

  name               = "github-actions-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.github_assume_role[each.key].json

  tags = {
    ManagedBy   = "terraform"
    Purpose     = "GitHub Actions OIDC"
    Environment = each.key
    Repository  = var.github_repo
  }
}

# ===========================================================================
# Deploy Permissions — shared policy attached to both roles
# ===========================================================================

# ---------------------------------------------------------------------------
# Policy 1: Core compute & storage (Lambda, S3, ECR, DynamoDB, API Gateway)
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "deploy_core" {
  statement {
    sid       = "Lambda"
    effect    = "Allow"
    actions   = ["lambda:*"]
    resources = ["*"]
  }

  statement {
    sid     = "S3"
    effect  = "Allow"
    actions = ["s3:*"]
    resources = [
      "arn:aws:s3:::lassare-*",
      "arn:aws:s3:::lassare-*/*",
    ]
  }

  statement {
    sid       = "ECRAuth"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid       = "ECRRepo"
    effect    = "Allow"
    actions   = ["ecr:*"]
    resources = ["arn:aws:ecr:${var.aws_region}:${var.aws_account_id}:repository/lassare-*"]
  }

  statement {
    sid       = "DynamoDB"
    effect    = "Allow"
    actions   = ["dynamodb:*"]
    resources = ["arn:aws:dynamodb:${var.aws_region}:${var.aws_account_id}:table/lassare-*"]
  }

  statement {
    sid       = "APIGateway"
    effect    = "Allow"
    actions   = ["apigateway:*"]
    resources = ["arn:aws:apigateway:${var.aws_region}::/*"]
  }

  statement {
    sid       = "STS"
    effect    = "Allow"
    actions   = ["sts:GetCallerIdentity"]
    resources = ["*"]
  }

  # IAM: read-only for all, write scoped to lassare-* resources
  statement {
    sid    = "IAMRead"
    effect = "Allow"
    actions = [
      "iam:GetRole",
      "iam:GetRolePolicy",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      "iam:ListPolicyVersions",
      "iam:ListInstanceProfilesForRole",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "IAMWrite"
    effect = "Allow"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRole",
      "iam:UpdateRole",
      "iam:UpdateAssumeRolePolicy",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy",
      "iam:PassRole",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:CreatePolicy",
      "iam:DeletePolicy",
      "iam:TagPolicy",
      "iam:UntagPolicy",
      "iam:CreatePolicyVersion",
      "iam:DeletePolicyVersion",
      "iam:CreateServiceLinkedRole",
    ]
    resources = [
      "arn:aws:iam::${var.aws_account_id}:role/lassare-*",
      "arn:aws:iam::${var.aws_account_id}:policy/lassare-*",
      "arn:aws:iam::${var.aws_account_id}:role/aws-service-role/*",
    ]
  }
}

# ---------------------------------------------------------------------------
# Policy 2: Supporting services (Cognito, SES, SQS, Amplify, CloudFront, etc.)
# ---------------------------------------------------------------------------
data "aws_iam_policy_document" "deploy_services" {
  statement {
    sid       = "SecretsManager"
    effect    = "Allow"
    actions   = ["secretsmanager:*"]
    resources = ["arn:aws:secretsmanager:${var.aws_region}:${var.aws_account_id}:secret:lassare/*"]
  }

  statement {
    sid       = "CloudFront"
    effect    = "Allow"
    actions   = ["cloudfront:*"]
    resources = ["*"]
  }

  statement {
    sid       = "EventBridge"
    effect    = "Allow"
    actions   = ["events:*"]
    resources = ["arn:aws:events:${var.aws_region}:${var.aws_account_id}:rule/lassare-*"]
  }

  statement {
    sid       = "Cognito"
    effect    = "Allow"
    actions   = ["cognito-idp:*"]
    resources = ["arn:aws:cognito-idp:${var.aws_region}:${var.aws_account_id}:userpool/*"]
  }

  statement {
    sid       = "SES"
    effect    = "Allow"
    actions   = ["ses:*"]
    resources = ["*"]
  }

  statement {
    sid       = "SQS"
    effect    = "Allow"
    actions   = ["sqs:*"]
    resources = [
      "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:lassare-*",
      "arn:aws:sqs:${var.aws_region}:${var.aws_account_id}:webhook-dlq-*",
    ]
  }

  statement {
    sid       = "SNS"
    effect    = "Allow"
    actions   = ["sns:*"]
    resources = ["arn:aws:sns:${var.aws_region}:${var.aws_account_id}:lassare-*"]
  }

  statement {
    sid       = "CloudWatchLogs"
    effect    = "Allow"
    actions   = ["logs:*"]
    resources = ["*"]
  }

  statement {
    sid       = "CloudWatch"
    effect    = "Allow"
    actions   = ["cloudwatch:*"]
    resources = ["*"]
  }

  statement {
    sid       = "Amplify"
    effect    = "Allow"
    actions   = ["amplify:*"]
    resources = ["*"]
  }

  statement {
    sid       = "ACM"
    effect    = "Allow"
    actions   = ["acm:Describe*", "acm:List*", "acm:Get*"]
    resources = ["*"]
  }

  statement {
    sid       = "Route53"
    effect    = "Allow"
    actions   = ["route53:GetHostedZone", "route53:ListHostedZones", "route53:ChangeResourceRecordSets", "route53:GetChange", "route53:ListResourceRecordSets", "route53:ListTagsForResource"]
    resources = ["*"]
  }

  statement {
    sid       = "SSM"
    effect    = "Allow"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:PutParameter", "ssm:DeleteParameter", "ssm:AddTagsToResource", "ssm:ListTagsForResource"]
    resources = ["arn:aws:ssm:${var.aws_region}:${var.aws_account_id}:parameter/lassare/*"]
  }
}

resource "aws_iam_policy" "deploy_core" {
  name   = "lassare-github-actions-deploy-core"
  policy = data.aws_iam_policy_document.deploy_core.json

  tags = {
    ManagedBy = "terraform"
    Purpose   = "GitHub Actions - core deployment permissions"
  }
}

resource "aws_iam_policy" "deploy_services" {
  name   = "lassare-github-actions-deploy-services"
  policy = data.aws_iam_policy_document.deploy_services.json

  tags = {
    ManagedBy = "terraform"
    Purpose   = "GitHub Actions - supporting service permissions"
  }
}

resource "aws_iam_role_policy_attachment" "deploy_core" {
  for_each = toset(local.environments)

  role       = aws_iam_role.github_actions[each.key].name
  policy_arn = aws_iam_policy.deploy_core.arn
}

resource "aws_iam_role_policy_attachment" "deploy_services" {
  for_each = toset(local.environments)

  role       = aws_iam_role.github_actions[each.key].name
  policy_arn = aws_iam_policy.deploy_services.arn
}
