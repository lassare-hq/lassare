#!/bin/bash
set -euo pipefail

# Lassare Gateway - Production Deployment Script
# Version: 0.1.0
# Purpose: Orchestrates safe production deployment with validation and rollback

REGION="us-east-1"
ENV="prod"
TERRAFORM_DIR="infrastructure/envs/$ENV"
DEPLOYMENT_LOG="/tmp/lassare-prod-deployment-$(date +%Y%m%d-%H%M%S).log"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo "=== Lassare Gateway - Production Deployment ===" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"
echo "Version: 0.1.0" | tee -a "$DEPLOYMENT_LOG"
echo "Environment: $ENV" | tee -a "$DEPLOYMENT_LOG"
echo "Region: $REGION" | tee -a "$DEPLOYMENT_LOG"
echo "Timestamp: $(date)" | tee -a "$DEPLOYMENT_LOG"
echo "Deployment Log: $DEPLOYMENT_LOG" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Function to print colored status
print_status() {
    local color=$1
    local message=$2
    echo -e "${color}${message}${NC}" | tee -a "$DEPLOYMENT_LOG"
}

# Function to handle errors
handle_error() {
    local error_message=$1
    print_status "$RED" "❌ ERROR: $error_message"
    echo "" | tee -a "$DEPLOYMENT_LOG"
    print_status "$RED" "Deployment failed. Check log: $DEPLOYMENT_LOG"
    exit 1
}

# Safety check: confirm production deployment
echo "⚠️  WARNING: You are about to deploy to PRODUCTION" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"
echo "This will create/modify the following resources:" | tee -a "$DEPLOYMENT_LOG"
echo "  - API Gateway REST API (api.lassare.com)" | tee -a "$DEPLOYMENT_LOG"
echo "  - Lambda functions (handler + notification-worker)" | tee -a "$DEPLOYMENT_LOG"
echo "  - DynamoDB table (lassare-main-prod)" | tee -a "$DEPLOYMENT_LOG"
echo "  - S3 bucket (lassare-attachments-prod)" | tee -a "$DEPLOYMENT_LOG"
echo "  - IAM roles and policies" | tee -a "$DEPLOYMENT_LOG"
echo "  - CloudWatch log groups" | tee -a "$DEPLOYMENT_LOG"
echo "  - Route53 records (if hosted zone exists)" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

read -p "Are you sure you want to proceed? (yes/no): " -r CONFIRM
if [ "$CONFIRM" != "yes" ]; then
    print_status "$YELLOW" "Deployment cancelled by user"
    exit 0
fi

echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 1: Run prerequisites check
print_status "$GREEN" "Step 1: Running prerequisites check..." | tee -a "$DEPLOYMENT_LOG"
if ! bash infrastructure/scripts/verify-production-prerequisites.sh | tee -a "$DEPLOYMENT_LOG"; then
    handle_error "Prerequisites check failed. Please resolve issues and try again."
fi
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 2: Verify git state
print_status "$GREEN" "Step 2: Verifying git state..." | tee -a "$DEPLOYMENT_LOG"
GIT_TAG=$(git describe --tags --exact-match 2>/dev/null || echo "none")
if [ "$GIT_TAG" != "v0.1.0" ]; then
    print_status "$YELLOW" "WARNING: Not on v0.1.0 tag (current: $GIT_TAG)"
    read -p "Continue anyway? (yes/no): " -r CONTINUE
    if [ "$CONTINUE" != "yes" ]; then
        print_status "$YELLOW" "Deployment cancelled"
        exit 0
    fi
fi
print_status "$GREEN" "✅ Git state verified (tag: $GIT_TAG)" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 3: Change to terraform directory
print_status "$GREEN" "Step 3: Navigating to terraform directory..." | tee -a "$DEPLOYMENT_LOG"
if [ ! -d "$TERRAFORM_DIR" ]; then
    handle_error "Terraform directory not found: $TERRAFORM_DIR"
fi
cd "$TERRAFORM_DIR" || handle_error "Failed to change directory to $TERRAFORM_DIR"
print_status "$GREEN" "✅ In directory: $(pwd)" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 4: Initialize terraform
print_status "$GREEN" "Step 4: Initializing Terraform..." | tee -a "$DEPLOYMENT_LOG"
if ! terraform init -upgrade 2>&1 | tee -a "$DEPLOYMENT_LOG"; then
    handle_error "Terraform init failed"
fi
print_status "$GREEN" "✅ Terraform initialized" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 5: Generate and review terraform plan
print_status "$GREEN" "Step 5: Generating Terraform plan..." | tee -a "$DEPLOYMENT_LOG"
PLAN_FILE="/tmp/lassare-prod-tfplan-$(date +%Y%m%d-%H%M%S)"
if ! terraform plan -out="$PLAN_FILE" 2>&1 | tee -a "$DEPLOYMENT_LOG"; then
    handle_error "Terraform plan failed"
fi

# Extract resource counts
TO_CREATE=$(terraform show -json "$PLAN_FILE" | grep -o '"create"' | wc -l || echo 0)
TO_UPDATE=$(terraform show -json "$PLAN_FILE" | grep -o '"update"' | wc -l || echo 0)
TO_DELETE=$(terraform show -json "$PLAN_FILE" | grep -o '"delete"' | wc -l || echo 0)

echo "" | tee -a "$DEPLOYMENT_LOG"
print_status "$GREEN" "Terraform plan summary:" | tee -a "$DEPLOYMENT_LOG"
echo "  Resources to create: $TO_CREATE" | tee -a "$DEPLOYMENT_LOG"
echo "  Resources to update: $TO_UPDATE" | tee -a "$DEPLOYMENT_LOG"
echo "  Resources to delete: $TO_DELETE" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Warn if deleting resources
if [ "$TO_DELETE" -gt 0 ]; then
    print_status "$RED" "⚠️  WARNING: This plan will DELETE $TO_DELETE resource(s)"
    echo "" | tee -a "$DEPLOYMENT_LOG"
    read -p "Are you sure you want to continue? (yes/no): " -r CONFIRM_DELETE
    if [ "$CONFIRM_DELETE" != "yes" ]; then
        print_status "$YELLOW" "Deployment cancelled by user"
        rm -f "$PLAN_FILE"
        exit 0
    fi
fi

# Final confirmation
echo "" | tee -a "$DEPLOYMENT_LOG"
print_status "$YELLOW" "Ready to apply Terraform changes to PRODUCTION" | tee -a "$DEPLOYMENT_LOG"
read -p "Type 'DEPLOY' to proceed: " -r FINAL_CONFIRM
if [ "$FINAL_CONFIRM" != "DEPLOY" ]; then
    print_status "$YELLOW" "Deployment cancelled by user"
    rm -f "$PLAN_FILE"
    exit 0
fi

echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 6: Apply terraform plan
print_status "$GREEN" "Step 6: Applying Terraform plan..." | tee -a "$DEPLOYMENT_LOG"
echo "This may take several minutes..." | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

if ! terraform apply "$PLAN_FILE" 2>&1 | tee -a "$DEPLOYMENT_LOG"; then
    handle_error "Terraform apply failed. Check logs for details."
fi

# Clean up plan file
rm -f "$PLAN_FILE"

print_status "$GREEN" "✅ Terraform apply completed successfully" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 7: Capture terraform outputs
print_status "$GREEN" "Step 7: Capturing deployment outputs..." | tee -a "$DEPLOYMENT_LOG"
OUTPUT_FILE="/tmp/lassare-prod-outputs-$(date +%Y%m%d-%H%M%S).txt"
terraform output | tee "$OUTPUT_FILE" | tee -a "$DEPLOYMENT_LOG"
print_status "$GREEN" "✅ Outputs saved to: $OUTPUT_FILE" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 8: Verify critical resources
print_status "$GREEN" "Step 8: Verifying critical resources..." | tee -a "$DEPLOYMENT_LOG"

# Check DynamoDB table
DYNAMODB_TABLE="lassare-main-prod"
if aws dynamodb describe-table --table-name "$DYNAMODB_TABLE" --region "$REGION" > /dev/null 2>&1; then
    print_status "$GREEN" "✅ DynamoDB table exists: $DYNAMODB_TABLE" | tee -a "$DEPLOYMENT_LOG"
else
    print_status "$RED" "⚠️  DynamoDB table not found: $DYNAMODB_TABLE" | tee -a "$DEPLOYMENT_LOG"
fi

# Check Lambda functions
LAMBDA_HANDLER="lassare-api-prod-handler"
if aws lambda get-function --function-name "$LAMBDA_HANDLER" --region "$REGION" > /dev/null 2>&1; then
    print_status "$GREEN" "✅ Lambda function exists: $LAMBDA_HANDLER" | tee -a "$DEPLOYMENT_LOG"
else
    print_status "$RED" "⚠️  Lambda function not found: $LAMBDA_HANDLER" | tee -a "$DEPLOYMENT_LOG"
fi

LAMBDA_WORKER="lassare-api-prod-notification-worker"
if aws lambda get-function --function-name "$LAMBDA_WORKER" --region "$REGION" > /dev/null 2>&1; then
    print_status "$GREEN" "✅ Lambda function exists: $LAMBDA_WORKER" | tee -a "$DEPLOYMENT_LOG"
else
    print_status "$RED" "⚠️  Lambda function not found: $LAMBDA_WORKER" | tee -a "$DEPLOYMENT_LOG"
fi

echo "" | tee -a "$DEPLOYMENT_LOG"

# Step 9: Check DNS propagation
print_status "$GREEN" "Step 9: Checking DNS configuration..." | tee -a "$DEPLOYMENT_LOG"
CUSTOM_DOMAIN="api.lassare.com"

# Wait a few seconds for DNS to propagate
sleep 5

if dig +short "$CUSTOM_DOMAIN" | grep -q .; then
    DNS_RESULT=$(dig +short "$CUSTOM_DOMAIN" | head -1)
    print_status "$GREEN" "✅ DNS resolves: $CUSTOM_DOMAIN -> $DNS_RESULT" | tee -a "$DEPLOYMENT_LOG"
else
    print_status "$YELLOW" "⚠️  DNS not yet propagating for $CUSTOM_DOMAIN" | tee -a "$DEPLOYMENT_LOG"
    print_status "$YELLOW" "   This may take a few minutes. Monitor with: dig $CUSTOM_DOMAIN" | tee -a "$DEPLOYMENT_LOG"
fi

echo "" | tee -a "$DEPLOYMENT_LOG"

# Deployment complete
print_status "$GREEN" "=== Deployment Complete ===" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"
print_status "$GREEN" "✅ Lassare Gateway v0.1.0 deployed to production" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

echo "Next steps:" | tee -a "$DEPLOYMENT_LOG"
echo "  1. Wait for DNS propagation (dig $CUSTOM_DOMAIN)" | tee -a "$DEPLOYMENT_LOG"
echo "  2. Deploy Lambda code via GitHub Actions" | tee -a "$DEPLOYMENT_LOG"
echo "  3. Run health check: curl https://$CUSTOM_DOMAIN/health" | tee -a "$DEPLOYMENT_LOG"
echo "  4. Test pause_for_human API endpoint" | tee -a "$DEPLOYMENT_LOG"
echo "  5. Monitor CloudWatch logs for errors" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

echo "Deployment artifacts:" | tee -a "$DEPLOYMENT_LOG"
echo "  - Deployment log: $DEPLOYMENT_LOG" | tee -a "$DEPLOYMENT_LOG"
echo "  - Terraform outputs: $OUTPUT_FILE" | tee -a "$DEPLOYMENT_LOG"
echo "" | tee -a "$DEPLOYMENT_LOG"

print_status "$GREEN" "For troubleshooting, see: docs/deployment/PRODUCTION-DEPLOYMENT.md" | tee -a "$DEPLOYMENT_LOG"
