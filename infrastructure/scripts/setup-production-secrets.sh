#!/bin/bash
set -euo pipefail

# Lassare Gateway - Production Secrets Setup Script
# Version: 0.1.0
# Purpose: Automates creation of AWS Secrets Manager secrets for production environment

REGION="us-east-1"
ENV="prod"

echo "=== Lassare Gateway - Production Secrets Setup ==="
echo ""
echo "This script will create the following secrets in AWS Secrets Manager:"
echo "  1. lassare/prod/jwt-secret"
echo "  2. lassare/prod/slack-credentials (optional)"
echo "  3. lassare/prod/sendgrid-api-key (optional)"
echo ""
echo "Region: $REGION"
echo "Environment: $ENV"
echo ""

# Check AWS credentials
echo "Checking AWS credentials..."
if ! aws sts get-caller-identity --region "$REGION" > /dev/null 2>&1; then
    echo "❌ ERROR: AWS credentials not configured or invalid"
    echo "   Please run 'aws configure' or set AWS environment variables"
    exit 1
fi

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text --region "$REGION")
echo "✅ AWS Account: $ACCOUNT_ID"
echo ""

# Function to check if secret exists
secret_exists() {
    local secret_name=$1
    aws secretsmanager describe-secret \
        --secret-id "$secret_name" \
        --region "$REGION" \
        > /dev/null 2>&1
}

# Function to create or update secret
create_or_update_secret() {
    local secret_name=$1
    local secret_value=$2
    local description=$3

    if secret_exists "$secret_name"; then
        echo "⚠️  Secret '$secret_name' already exists"
        read -p "   Do you want to update it? (y/N): " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            aws secretsmanager update-secret \
                --secret-id "$secret_name" \
                --secret-string "$secret_value" \
                --region "$REGION" \
                > /dev/null
            echo "✅ Updated secret: $secret_name"
        else
            echo "⏭️  Skipped: $secret_name"
        fi
    else
        aws secretsmanager create-secret \
            --name "$secret_name" \
            --description "$description" \
            --secret-string "$secret_value" \
            --region "$REGION" \
            > /dev/null
        echo "✅ Created secret: $secret_name"
    fi
}

# 1. JWT Secret (REQUIRED)
echo "Step 1: JWT Signing Secret (REQUIRED)"
echo "Generating secure random JWT secret..."
JWT_SECRET=$(openssl rand -hex 32)
echo "Generated: ${JWT_SECRET:0:16}... (64 characters)"
echo ""

create_or_update_secret \
    "lassare/$ENV/jwt-secret" \
    "{\"jwt_secret\":\"$JWT_SECRET\"}" \
    "JWT signing secret for Lassare Gateway production"

echo ""

# 2. Slack Credentials (OPTIONAL)
echo "Step 2: Slack Credentials (OPTIONAL)"
read -p "Do you want to configure Slack integration now? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo ""
    echo "Please enter your Slack credentials:"
    echo "(You can find these in your Slack App settings at https://api.slack.com/apps)"
    echo ""

    read -p "Slack Bot Token (xoxb-...): " SLACK_BOT_TOKEN
    read -p "Slack Signing Secret: " SLACK_SIGNING_SECRET

    if [[ -n "$SLACK_BOT_TOKEN" && -n "$SLACK_SIGNING_SECRET" ]]; then
        SLACK_SECRET_VALUE=$(cat <<EOF
{
  "slack_bot_token": "$SLACK_BOT_TOKEN",
  "slack_signing_secret": "$SLACK_SIGNING_SECRET"
}
EOF
)
        create_or_update_secret \
            "lassare/$ENV/slack-credentials" \
            "$SLACK_SECRET_VALUE" \
            "Slack OAuth tokens for Lassare Gateway production"
    else
        echo "⏭️  Skipped: Slack credentials (empty values)"
    fi
else
    echo "⏭️  Skipped: Slack integration"
fi

echo ""

# 3. SendGrid API Key (OPTIONAL)
echo "Step 3: SendGrid API Key (OPTIONAL)"
echo "Note: Only needed if using SendGrid instead of AWS SES for email"
read -p "Do you want to configure SendGrid integration now? (y/N): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    echo ""
    read -p "SendGrid API Key (SG....): " SENDGRID_API_KEY

    if [[ -n "$SENDGRID_API_KEY" ]]; then
        create_or_update_secret \
            "lassare/$ENV/sendgrid-api-key" \
            "{\"api_key\":\"$SENDGRID_API_KEY\"}" \
            "SendGrid API key for Lassare Gateway production"
    else
        echo "⏭️  Skipped: SendGrid API key (empty value)"
    fi
else
    echo "⏭️  Skipped: SendGrid integration"
fi

echo ""
echo "=== Secrets Setup Complete ==="
echo ""
echo "Created/Updated secrets:"

# List all lassare production secrets
echo ""
aws secretsmanager list-secrets \
    --region "$REGION" \
    --query "SecretList[?starts_with(Name, 'lassare/$ENV/')].{Name:Name,Description:Description,LastChangedDate:LastChangedDate}" \
    --output table

echo ""
echo "✅ Production secrets are ready"
echo ""
echo "Next steps:"
echo "  1. Verify SES sender email: ./infrastructure/scripts/verify-production-prerequisites.sh"
echo "  2. Deploy infrastructure: ./infrastructure/scripts/deploy-production.sh"
echo ""
