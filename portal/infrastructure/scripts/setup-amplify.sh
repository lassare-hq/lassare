#!/bin/bash
# AWS Amplify Hosting Setup Script
# Creates and configures Amplify app for Lassare Customer Portal frontend
# Task: Create Amplify app via AWS CLI with GitHub repository connection

set -e  # Exit on any error

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Function to print colored output
print_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

print_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check required environment variables
check_prerequisites() {
    print_info "Checking prerequisites..."

    if [ -z "$ENVIRONMENT" ]; then
        print_error "ENVIRONMENT variable not set (e.g., dev, prod)"
        exit 1
    fi

    if [ -z "$GITHUB_REPO_URL" ]; then
        print_error "GITHUB_REPO_URL variable not set (e.g., https://github.com/org/repo)"
        exit 1
    fi

    if [ -z "$GITHUB_TOKEN" ]; then
        print_warn "GITHUB_TOKEN not set - you'll need to manually connect GitHub in the Amplify console"
    fi

    # Check AWS CLI is installed
    if ! command -v aws &> /dev/null; then
        print_error "AWS CLI not installed. Install from: https://aws.amazon.com/cli/"
        exit 1
    fi

    # Check AWS credentials are configured
    if ! aws sts get-caller-identity &> /dev/null; then
        print_error "AWS credentials not configured. Run 'aws configure'"
        exit 1
    fi

    print_info "Prerequisites check passed"
}

# Get infrastructure outputs from Terraform
get_terraform_outputs() {
    print_info "Reading Terraform outputs..."

    cd "$(dirname "$0")/.."  # Move to infrastructure directory

    # Get API Gateway URL
    API_URL=$(terraform output -raw api_gateway_url 2>/dev/null || echo "")
    if [ -z "$API_URL" ]; then
        print_warn "Could not read API Gateway URL from Terraform. You'll need to set this manually."
        API_URL="https://api-${ENVIRONMENT}.lassare.com"
    fi

    # Get Cognito User Pool ID
    COGNITO_POOL_ID=$(terraform output -raw cognito_user_pool_id 2>/dev/null || echo "")
    if [ -z "$COGNITO_POOL_ID" ]; then
        print_error "Could not read Cognito User Pool ID from Terraform"
        exit 1
    fi

    # Get Cognito Client ID
    COGNITO_CLIENT_ID=$(terraform output -raw cognito_client_id 2>/dev/null || echo "")
    if [ -z "$COGNITO_CLIENT_ID" ]; then
        print_error "Could not read Cognito Client ID from Terraform"
        exit 1
    fi

    # Get AWS Region
    AWS_REGION=$(terraform output -raw aws_region 2>/dev/null || aws configure get region || echo "us-east-1")

    # Get Turnstile site key (for signup captcha)
    TURNSTILE_SITE_KEY=$(terraform output -raw turnstile_site_key 2>/dev/null || echo "")
    if [ -z "$TURNSTILE_SITE_KEY" ]; then
        print_warn "Turnstile site key not set in Terraform. Signup captcha will use test mode."
    fi

    print_info "Terraform outputs retrieved:"
    print_info "  API URL: $API_URL"
    print_info "  Cognito Pool ID: $COGNITO_POOL_ID"
    print_info "  Cognito Client ID: $COGNITO_CLIENT_ID"
    print_info "  AWS Region: $AWS_REGION"
    print_info "  Turnstile Site Key: ${TURNSTILE_SITE_KEY:-'(not set)'}"
}

# Create Amplify app
create_amplify_app() {
    print_info "Creating Amplify app..."

    APP_NAME="lassare-portal-${ENVIRONMENT}"

    # Check if app already exists
    EXISTING_APP=$(aws amplify list-apps --region "$AWS_REGION" --query "apps[?name=='$APP_NAME'].appId" --output text 2>/dev/null || echo "")

    if [ -n "$EXISTING_APP" ]; then
        print_warn "Amplify app '$APP_NAME' already exists (ID: $EXISTING_APP)"
        AMPLIFY_APP_ID="$EXISTING_APP"
        return 0
    fi

    # Create build spec for Next.js 15
    BUILD_SPEC=$(cat <<'EOF'
version: 1
frontend:
  phases:
    preBuild:
      commands:
        - cd portal/frontend
        - npm ci
    build:
      commands:
        - npm run build
  artifacts:
    baseDirectory: portal/frontend/.next
    files:
      - '**/*'
  cache:
    paths:
      - portal/frontend/node_modules/**/*
EOF
)

    # Create Amplify app
    AMPLIFY_APP_ID=$(aws amplify create-app \
        --name "$APP_NAME" \
        --repository "$GITHUB_REPO_URL" \
        --platform WEB_COMPUTE \
        --build-spec "$BUILD_SPEC" \
        --enable-branch-auto-build \
        --region "$AWS_REGION" \
        --tags "Environment=$ENVIRONMENT,Feature=002-customer-portal,ManagedBy=Script" \
        --query 'app.appId' \
        --output text)

    if [ -z "$AMPLIFY_APP_ID" ]; then
        print_error "Failed to create Amplify app"
        exit 1
    fi

    print_info "Amplify app created successfully: $AMPLIFY_APP_ID"
}

# Set environment variables for Amplify app
set_environment_variables() {
    print_info "Setting Amplify environment variables..."

    # Build environment variables list
    ENV_VARS="NEXT_PUBLIC_API_URL=$API_URL"
    ENV_VARS="$ENV_VARS,NEXT_PUBLIC_COGNITO_REGION=$AWS_REGION"
    ENV_VARS="$ENV_VARS,NEXT_PUBLIC_COGNITO_USER_POOL_ID=$COGNITO_POOL_ID"
    ENV_VARS="$ENV_VARS,NEXT_PUBLIC_COGNITO_CLIENT_ID=$COGNITO_CLIENT_ID"
    ENV_VARS="$ENV_VARS,NEXT_PUBLIC_ENVIRONMENT=$ENVIRONMENT"

    # Add Turnstile site key if set
    if [ -n "$TURNSTILE_SITE_KEY" ]; then
        ENV_VARS="$ENV_VARS,NEXT_PUBLIC_TURNSTILE_SITE_KEY=$TURNSTILE_SITE_KEY"
    fi

    aws amplify update-app \
        --app-id "$AMPLIFY_APP_ID" \
        --region "$AWS_REGION" \
        --environment-variables "$ENV_VARS" \
        > /dev/null

    print_info "Environment variables set successfully"
}

# Create branch
create_branch() {
    print_info "Creating Amplify branch..."

    BRANCH_NAME=$([ "$ENVIRONMENT" = "prod" ] && echo "main" || echo "$ENVIRONMENT")
    STAGE=$([ "$ENVIRONMENT" = "prod" ] && echo "PRODUCTION" || echo "DEVELOPMENT")

    # Check if branch already exists
    EXISTING_BRANCH=$(aws amplify list-branches \
        --app-id "$AMPLIFY_APP_ID" \
        --region "$AWS_REGION" \
        --query "branches[?branchName=='$BRANCH_NAME'].branchName" \
        --output text 2>/dev/null || echo "")

    if [ -n "$EXISTING_BRANCH" ]; then
        print_warn "Branch '$BRANCH_NAME' already exists"
        return 0
    fi

    aws amplify create-branch \
        --app-id "$AMPLIFY_APP_ID" \
        --branch-name "$BRANCH_NAME" \
        --stage "$STAGE" \
        --framework "Next.js - SSR" \
        --enable-auto-build \
        --region "$AWS_REGION" \
        > /dev/null

    print_info "Branch '$BRANCH_NAME' created successfully"
}

# Save Amplify App ID to file for CI/CD
save_app_id() {
    print_info "Saving Amplify App ID..."

    # Save to .amplify-app-id file
    echo "$AMPLIFY_APP_ID" > "$(dirname "$0")/.amplify-app-id-${ENVIRONMENT}"

    print_info "App ID saved to: scripts/.amplify-app-id-${ENVIRONMENT}"
    print_info ""
    print_info "================================================"
    print_info "AMPLIFY_APP_ID=$AMPLIFY_APP_ID"
    print_info "================================================"
    print_info ""
    print_info "Add this to GitHub Secrets as AMPLIFY_APP_ID_${ENVIRONMENT}"
}

# Display next steps
show_next_steps() {
    print_info "=========================================="
    print_info "Amplify Setup Complete!"
    print_info "=========================================="
    print_info ""
    print_info "Next steps:"
    print_info "1. Connect GitHub repository manually in Amplify Console:"
    print_info "   https://console.aws.amazon.com/amplify/home?region=${AWS_REGION}#/${AMPLIFY_APP_ID}"
    print_info ""
    print_info "2. Add AMPLIFY_APP_ID to GitHub Secrets:"
    print_info "   gh secret set AMPLIFY_APP_ID_${ENVIRONMENT} --body=\"$AMPLIFY_APP_ID\""
    print_info ""
    print_info "3. Trigger first deployment:"
    print_info "   Push to '${BRANCH_NAME}' branch or trigger deployment via:"
    print_info "   aws amplify start-job --app-id $AMPLIFY_APP_ID --branch-name ${BRANCH_NAME} --job-type RELEASE --region ${AWS_REGION}"
    print_info ""
    print_info "4. (Optional) Configure custom domain:"
    print_info "   https://console.aws.amazon.com/amplify/home?region=${AWS_REGION}#/${AMPLIFY_APP_ID}/settings/customdomains"
    print_info ""
    print_info "Amplify App URL: https://${BRANCH_NAME}.${AMPLIFY_APP_ID}.amplifyapp.com"
}

# Main execution
main() {
    print_info "===== AWS Amplify Setup for Lassare Portal ====="
    print_info "Environment: $ENVIRONMENT"
    print_info ""

    check_prerequisites
    get_terraform_outputs
    create_amplify_app
    set_environment_variables
    create_branch
    save_app_id
    show_next_steps
}

# Run main function
main
