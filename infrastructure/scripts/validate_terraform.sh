#!/bin/bash
#
# Terraform Validation Script
#
# Validates all Terraform modules and environments.
# Run from repository root: ./infrastructure/scripts/validate_terraform.sh
#

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Counters
PASSED=0
FAILED=0
WARNINGS=0

# Helper functions
print_header() {
    echo ""
    echo -e "${BLUE}======================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}======================================${NC}"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
    ((PASSED++))
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
    ((FAILED++))
}

print_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
    ((WARNINGS++))
}

print_info() {
    echo -e "${BLUE}→ $1${NC}"
}

# Check prerequisites
check_prerequisites() {
    print_header "Checking Prerequisites"

    if command -v terraform &> /dev/null; then
        TERRAFORM_VERSION=$(terraform version -json | grep -o '"terraform_version":"[^"]*' | cut -d'"' -f4)
        print_success "Terraform installed: v${TERRAFORM_VERSION}"
    else
        print_error "Terraform not installed"
        echo "Install: https://developer.hashicorp.com/terraform/downloads"
        exit 1
    fi

    if command -v aws &> /dev/null; then
        print_success "AWS CLI installed"
    else
        print_warning "AWS CLI not installed (optional for validation)"
    fi
}

# Validate a single module
validate_module() {
    local module_path=$1
    local module_name=$2

    print_header "Validating Module: ${module_name}"

    cd "${module_path}"

    # Check if main.tf exists
    if [ ! -f "main.tf" ]; then
        print_error "main.tf not found in ${module_path}"
        return 1
    fi
    print_success "main.tf exists"

    # Check if variables.tf exists
    if [ ! -f "variables.tf" ]; then
        print_warning "variables.tf not found (recommended)"
    else
        print_success "variables.tf exists"
    fi

    # Check if README.md exists
    if [ ! -f "README.md" ]; then
        print_warning "README.md not found (recommended)"
    else
        print_success "README.md exists"
    fi

    # Terraform init (without backend)
    print_info "Running terraform init..."
    if terraform init -backend=false &> /tmp/tf_init.log; then
        print_success "terraform init succeeded"
    else
        print_error "terraform init failed"
        cat /tmp/tf_init.log
        return 1
    fi

    # Terraform validate
    print_info "Running terraform validate..."
    if terraform validate &> /tmp/tf_validate.log; then
        print_success "terraform validate succeeded"
    else
        print_error "terraform validate failed"
        cat /tmp/tf_validate.log
        return 1
    fi

    # Terraform fmt check
    print_info "Running terraform fmt -check..."
    if terraform fmt -check -recursive &> /tmp/tf_fmt.log; then
        print_success "terraform fmt check passed"
    else
        print_warning "terraform fmt check failed (run 'terraform fmt -recursive' to fix)"
        cat /tmp/tf_fmt.log
    fi

    # Check for hardcoded values
    print_info "Checking for hardcoded values..."
    if grep -r "AKIA" . --include="*.tf" &> /dev/null; then
        print_error "Found hardcoded AWS access key!"
    else
        print_success "No hardcoded AWS access keys"
    fi

    if grep -r "aws_secret_access_key" . --include="*.tf" &> /dev/null; then
        print_error "Found hardcoded AWS secret!"
    else
        print_success "No hardcoded AWS secrets"
    fi

    cd - &> /dev/null
}

# Main validation
main() {
    print_header "Terraform Infrastructure Validation"
    echo "Starting validation at $(date)"
    echo ""

    # Get repository root
    REPO_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
    INFRA_ROOT="${REPO_ROOT}/infrastructure"

    if [ ! -d "${INFRA_ROOT}" ]; then
        print_error "Infrastructure directory not found: ${INFRA_ROOT}"
        exit 1
    fi

    cd "${INFRA_ROOT}"

    # Check prerequisites
    check_prerequisites

    # Validate modules
    print_header "Validating Modules"

    if [ -d "modules/dynamodb" ]; then
        validate_module "${INFRA_ROOT}/modules/dynamodb" "DynamoDB"
    else
        print_warning "DynamoDB module not found"
    fi

    if [ -d "modules/lambda" ]; then
        validate_module "${INFRA_ROOT}/modules/lambda" "Lambda"
    else
        print_warning "Lambda module not found"
    fi

    if [ -d "modules/api_gateway" ]; then
        validate_module "${INFRA_ROOT}/modules/api_gateway" "API Gateway"
    else
        print_warning "API Gateway module not found"
    fi

    # Validate environments
    print_header "Validating Environments"

    for env in dev staging prod; do
        if [ -d "envs/${env}" ]; then
            validate_module "${INFRA_ROOT}/envs/${env}" "Environment: ${env}"
        else
            print_info "Environment '${env}' not found (skipping)"
        fi
    done

    # Summary
    print_header "Validation Summary"
    echo ""
    echo -e "${GREEN}Passed:   ${PASSED}${NC}"
    echo -e "${YELLOW}Warnings: ${WARNINGS}${NC}"
    echo -e "${RED}Failed:   ${FAILED}${NC}"
    echo ""

    if [ ${FAILED} -eq 0 ]; then
        echo -e "${GREEN}✓ All validations passed!${NC}"
        echo ""
        echo "Next steps:"
        echo "  1. Review terraform plan: cd infrastructure/envs/dev && terraform plan"
        echo "  2. Estimate costs: infracost breakdown --path ."
        echo "  3. Deploy: terraform apply"
        exit 0
    else
        echo -e "${RED}✗ Validation failed with ${FAILED} error(s)${NC}"
        echo ""
        echo "Fix the errors above and run validation again."
        exit 1
    fi
}

# Run main function
main
