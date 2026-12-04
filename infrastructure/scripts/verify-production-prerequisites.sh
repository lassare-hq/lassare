#!/bin/bash
set -euo pipefail

# Lassare Gateway - Production Prerequisites Verification Script
# Version: 0.1.0
# Purpose: Validates all requirements before production deployment

REGION="us-east-1"
ENV="prod"
CERT_ARN="arn:aws:acm:us-east-1:123456789012:certificate/a4e1b919-c90f-49a2-afd8-32b3f9462b32"
CUSTOM_DOMAIN="api.lassare.com"

PASS_COUNT=0
FAIL_COUNT=0
WARN_COUNT=0

echo "=== Lassare Gateway - Production Prerequisites Check ==="
echo ""
echo "Environment: $ENV"
echo "Region: $REGION"
echo "Custom Domain: $CUSTOM_DOMAIN"
echo ""

# Function to print status
print_status() {
    local status=$1
    local message=$2
    case $status in
        "PASS")
            echo "✅ PASS: $message"
            ((PASS_COUNT++))
            ;;
        "FAIL")
            echo "❌ FAIL: $message"
            ((FAIL_COUNT++))
            ;;
        "WARN")
            echo "⚠️  WARN: $message"
            ((WARN_COUNT++))
            ;;
        "INFO")
            echo "ℹ️  INFO: $message"
            ;;
    esac
}

# 1. AWS Credentials
echo "=== 1. AWS Credentials ==="
if aws sts get-caller-identity --region "$REGION" > /dev/null 2>&1; then
    ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text --region "$REGION")
    IDENTITY=$(aws sts get-caller-identity --query Arn --output text --region "$REGION")
    print_status "PASS" "AWS credentials valid"
    print_status "INFO" "Account: $ACCOUNT_ID"
    print_status "INFO" "Identity: $IDENTITY"
else
    print_status "FAIL" "AWS credentials not configured or invalid"
fi
echo ""

# 2. Required Secrets
echo "=== 2. AWS Secrets Manager ==="

# JWT Secret (required)
if aws secretsmanager describe-secret --secret-id "lassare/$ENV/jwt-secret" --region "$REGION" > /dev/null 2>&1; then
    print_status "PASS" "JWT secret exists (lassare/$ENV/jwt-secret)"
else
    print_status "FAIL" "JWT secret missing (lassare/$ENV/jwt-secret)"
    print_status "INFO" "Run: ./infrastructure/scripts/setup-production-secrets.sh"
fi

# Slack credentials (optional)
if aws secretsmanager describe-secret --secret-id "lassare/$ENV/slack-credentials" --region "$REGION" > /dev/null 2>&1; then
    print_status "PASS" "Slack credentials exist (lassare/$ENV/slack-credentials)"
else
    print_status "WARN" "Slack credentials not configured (optional)"
fi

# SendGrid API key (optional)
if aws secretsmanager describe-secret --secret-id "lassare/$ENV/sendgrid-api-key" --region "$REGION" > /dev/null 2>&1; then
    print_status "PASS" "SendGrid API key exists (lassare/$ENV/sendgrid-api-key)"
else
    print_status "WARN" "SendGrid API key not configured (optional, using SES)"
fi

echo ""

# 3. ACM Certificate
echo "=== 3. ACM Certificate ==="
if CERT_STATUS=$(aws acm describe-certificate --certificate-arn "$CERT_ARN" --region "$REGION" --query 'Certificate.Status' --output text 2>/dev/null); then
    if [ "$CERT_STATUS" = "ISSUED" ]; then
        print_status "PASS" "ACM certificate is ISSUED"

        # Check domains covered
        DOMAINS=$(aws acm describe-certificate --certificate-arn "$CERT_ARN" --region "$REGION" --query 'Certificate.SubjectAlternativeNames' --output text)
        print_status "INFO" "Covers domains: $DOMAINS"
    else
        print_status "FAIL" "ACM certificate status: $CERT_STATUS (expected: ISSUED)"
    fi
else
    print_status "FAIL" "ACM certificate not found: $CERT_ARN"
fi
echo ""

# 4. SES Email Verification
echo "=== 4. SES Email Configuration ==="

# Check for verified email addresses
VERIFIED_EMAILS=$(aws ses list-verified-email-addresses --region "$REGION" --query "VerifiedEmailAddresses[?contains(@, 'lassare.com')]" --output text 2>/dev/null || echo "")

if [ -n "$VERIFIED_EMAILS" ]; then
    print_status "PASS" "SES verified emails found: $VERIFIED_EMAILS"
else
    # Check for verified domain
    VERIFIED_DOMAINS=$(aws ses list-identities --region "$REGION" --query "Identities[?contains(@, 'lassare.com')]" --output text 2>/dev/null || echo "")

    if [ -n "$VERIFIED_DOMAINS" ]; then
        print_status "PASS" "SES verified domain: $VERIFIED_DOMAINS"
    else
        print_status "FAIL" "No SES verified emails or domains for lassare.com"
        print_status "INFO" "Run: aws ses verify-email-identity --email-address notifications@lassare.com --region $REGION"
    fi
fi

# Check SES sending quota
SEND_QUOTA=$(aws ses get-send-quota --region "$REGION" 2>/dev/null || echo "")
if [ -n "$SEND_QUOTA" ]; then
    MAX_24HR=$(echo "$SEND_QUOTA" | grep -o '"Max24HourSend": [0-9.]*' | awk '{print $2}')
    SENT_LAST_24HR=$(echo "$SEND_QUOTA" | grep -o '"SentLast24Hours": [0-9.]*' | awk '{print $2}')
    print_status "INFO" "SES quota: $SENT_LAST_24HR / $MAX_24HR emails (24h)"
fi

echo ""

# 5. Terraform Configuration
echo "=== 5. Terraform Configuration ==="

TERRAFORM_DIR="infrastructure/envs/$ENV"
if [ -d "$TERRAFORM_DIR" ]; then
    print_status "PASS" "Terraform directory exists: $TERRAFORM_DIR"

    # Check terraform.tfvars
    if [ -f "$TERRAFORM_DIR/terraform.tfvars" ]; then
        print_status "PASS" "terraform.tfvars exists"

        # Validate expected values
        if grep -q "custom_domain_name.*=.*\"$CUSTOM_DOMAIN\"" "$TERRAFORM_DIR/terraform.tfvars"; then
            print_status "PASS" "Custom domain configured: $CUSTOM_DOMAIN"
        else
            print_status "FAIL" "Custom domain not configured in terraform.tfvars"
        fi

        if grep -q "acm_certificate_arn.*=.*\"$CERT_ARN\"" "$TERRAFORM_DIR/terraform.tfvars"; then
            print_status "PASS" "ACM certificate ARN configured"
        else
            print_status "FAIL" "ACM certificate ARN not configured in terraform.tfvars"
        fi
    else
        print_status "FAIL" "terraform.tfvars not found"
    fi

    # Check if terraform is initialized
    if [ -d "$TERRAFORM_DIR/.terraform" ]; then
        print_status "PASS" "Terraform initialized"
    else
        print_status "WARN" "Terraform not initialized"
        print_status "INFO" "Run: cd $TERRAFORM_DIR && terraform init"
    fi
else
    print_status "FAIL" "Terraform directory not found: $TERRAFORM_DIR"
fi

echo ""

# 6. Git Repository State
echo "=== 6. Git Repository ==="

# Check if on correct branch/tag
GIT_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")
GIT_TAG=$(git describe --tags --exact-match 2>/dev/null || echo "none")

print_status "INFO" "Current branch: $GIT_BRANCH"
print_status "INFO" "Current tag: $GIT_TAG"

if [ "$GIT_TAG" = "v0.1.0" ]; then
    print_status "PASS" "On release tag v0.1.0"
else
    print_status "WARN" "Not on v0.1.0 tag (current: $GIT_TAG)"
    print_status "INFO" "Consider: git checkout v0.1.0"
fi

# Check for uncommitted changes
if git diff-index --quiet HEAD --; then
    print_status "PASS" "No uncommitted changes"
else
    print_status "WARN" "Uncommitted changes detected"
fi

echo ""

# 7. Route53 (Optional)
echo "=== 7. DNS Configuration (Route53) ==="

# Check if lassare.com hosted zone exists
HOSTED_ZONES=$(aws route53 list-hosted-zones --query "HostedZones[?Name=='lassare.com.'].Id" --output text 2>/dev/null || echo "")

if [ -n "$HOSTED_ZONES" ]; then
    print_status "PASS" "Route53 hosted zone found for lassare.com"
    print_status "INFO" "DNS will be configured automatically by Terraform"
else
    print_status "WARN" "No Route53 hosted zone for lassare.com"
    print_status "INFO" "You'll need to manually configure DNS after deployment"
fi

echo ""

# 8. Summary
echo "=== Summary ==="
echo ""
echo "✅ Passed:  $PASS_COUNT"
echo "⚠️  Warnings: $WARN_COUNT"
echo "❌ Failed:  $FAIL_COUNT"
echo ""

if [ $FAIL_COUNT -eq 0 ]; then
    print_status "PASS" "All critical prerequisites met"
    echo ""
    echo "Ready for production deployment!"
    echo ""
    echo "Next steps:"
    echo "  1. Review terraform plan: cd $TERRAFORM_DIR && terraform plan"
    echo "  2. Deploy: ./infrastructure/scripts/deploy-production.sh"
    exit 0
else
    print_status "FAIL" "$FAIL_COUNT critical prerequisite(s) not met"
    echo ""
    echo "Please resolve failed checks before deploying to production."
    exit 1
fi
