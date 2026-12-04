# Infrastructure Testing Guide

Comprehensive guide for validating and testing Terraform modules before deployment.

## Quick Validation

Run this command to quickly validate all modules:

```bash
./scripts/validate_terraform.sh
```

## Manual Testing Steps

### 1. Syntax Validation

Validate Terraform syntax for all modules:

```bash
# Validate DynamoDB module
cd infrastructure/modules/dynamodb
terraform init -backend=false
terraform validate
terraform fmt -check

# Validate Lambda module
cd ../lambda
terraform init -backend=false
terraform validate
terraform fmt -check

# Validate API Gateway module
cd ../api_gateway
terraform init -backend=false
terraform validate
terraform fmt -check

# Validate dev environment
cd ../../envs/dev
terraform init -backend=false
terraform validate
terraform fmt -check
```

### 2. Plan Preview (Dry Run)

Preview what Terraform would create WITHOUT deploying:

```bash
cd infrastructure/envs/dev

# Initialize (downloads providers)
terraform init

# Preview changes
terraform plan

# Save plan to file for review
terraform plan -out=tfplan
terraform show tfplan
```

**Expected Output:**
- `Plan: X to add, 0 to change, 0 to destroy`
- No errors or warnings
- Resources look correct (DynamoDB table, Lambda functions, API Gateway)

### 3. Cost Estimation

Use Infracost to estimate costs before deploying:

```bash
# Install Infracost (one-time)
brew install infracost  # macOS
# OR
curl -fsSL https://raw.githubusercontent.com/infracost/infracost/master/scripts/install.sh | sh

# Estimate costs
cd infrastructure/envs/dev
terraform init
terraform plan -out=tfplan.binary
terraform show -json tfplan.binary > tfplan.json
infracost breakdown --path tfplan.json
```

### 4. Module Testing with Terratest (Advanced)

For comprehensive testing, use Terratest (Go-based testing framework):

```bash
# Install Go (if not installed)
brew install go

# Create test file (see infrastructure/test/dynamodb_test.go)
cd infrastructure/test
go test -v -timeout 30m
```

## Testing Checklist

### Pre-Deployment Checklist

- [ ] All modules pass `terraform validate`
- [ ] All modules pass `terraform fmt -check`
- [ ] No hardcoded values (use variables)
- [ ] Variables have descriptions and types
- [ ] Sensitive variables marked as `sensitive = true`
- [ ] Outputs defined for important values
- [ ] README.md exists for each module
- [ ] Example usage provided in module README
- [ ] Tags configured for all resources
- [ ] Cost estimation reviewed
- [ ] Security review completed (see below)

### Security Checklist

- [ ] KMS encryption enabled for DynamoDB
- [ ] CloudWatch logs encrypted with KMS
- [ ] Lambda functions have least-privilege IAM policies
- [ ] No hardcoded secrets or credentials
- [ ] Secrets stored in AWS Secrets Manager
- [ ] API Gateway has throttling configured
- [ ] WAF configured for production
- [ ] VPC security groups restrictive (if using VPC)
- [ ] S3 backend encrypted (if using remote state)
- [ ] DynamoDB state lock table configured

### Module-Specific Checks

#### DynamoDB Module

- [ ] GSI1 configured correctly for queries
- [ ] GSI2 configured for timeout monitoring (CRITICAL)
- [ ] TTL attribute named "ttl"
- [ ] Point-in-time recovery enabled
- [ ] Billing mode appropriate (PAY_PER_REQUEST for variable load)
- [ ] CloudWatch alarms configured

#### Lambda Module

- [ ] Runtime is python3.11
- [ ] Timeout appropriate (30s for API, 60s for workers)
- [ ] Memory size appropriate (512MB default)
- [ ] Environment variables configured
- [ ] IAM policies use least privilege
- [ ] CloudWatch log retention set
- [ ] DLQ configured for async functions
- [ ] Reserved concurrency set (if needed)

#### API Gateway Module

- [ ] Lambda integration configured
- [ ] CloudWatch logging enabled
- [ ] Throttling limits appropriate for environment
- [ ] Custom domain configured (for prod/staging)
- [ ] ACM certificate valid and verified
- [ ] CORS configured if needed
- [ ] WAF attached (for prod)

## Common Issues and Fixes

### Issue: "Error: Module not found"

**Cause:** Incorrect module source path

**Fix:**
```hcl
# Wrong
module "dynamodb" {
  source = "../../../modules/dynamodb"  # Too many levels up
}

# Correct
module "dynamodb" {
  source = "../../modules/dynamodb"  # From envs/dev
}
```

### Issue: "Error: Reference to undeclared resource"

**Cause:** Module output not defined or typo in reference

**Fix:**
```hcl
# Check module outputs
terraform output

# Verify reference
module.dynamodb.table_name  # Correct
module.dynamodb.name        # Wrong if output is "table_name"
```

### Issue: "Error: Cycle: module.api_gateway, module.api_handler"

**Cause:** Circular dependency between modules

**Fix:**
```hcl
# Pass invoke_arn directly, not function reference
lambda_invoke_arn = module.api_handler.function_invoke_arn  # Correct
lambda_invoke_arn = module.api_handler                      # Wrong
```

### Issue: "Error: Invalid count argument"

**Cause:** Count depends on computed value

**Fix:**
```hcl
# Use -target to apply in stages
terraform apply -target=module.dynamodb
terraform apply -target=module.api_handler
terraform apply
```

### Issue: "Error: Provider configuration not present"

**Cause:** Missing provider initialization

**Fix:**
```bash
# Ensure provider block exists
terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = "us-east-1"
}

# Re-initialize
rm -rf .terraform
terraform init
```

## Testing in Isolated Account

For safe testing, use a separate AWS account:

### 1. Create Test AWS Account

```bash
# Using AWS Organizations (if applicable)
aws organizations create-account \
  --email lassare-test@example.com \
  --account-name "Lassare Test"
```

### 2. Configure Test Profile

```bash
# ~/.aws/config
[profile lassare-test]
region = us-east-1
output = json

# ~/.aws/credentials
[lassare-test]
aws_access_key_id = YOUR_TEST_ACCESS_KEY
aws_secret_access_key = YOUR_TEST_SECRET_KEY
```

### 3. Deploy to Test Account

```bash
cd infrastructure/envs/dev

# Use test profile
export AWS_PROFILE=lassare-test

# Or specify in provider
terraform plan -var="aws_profile=lassare-test"
terraform apply -var="aws_profile=lassare-test"
```

### 4. Cleanup Test Resources

```bash
# Destroy everything
terraform destroy

# Verify nothing remains
aws dynamodb list-tables --profile lassare-test
aws lambda list-functions --profile lassare-test
aws apigateway get-rest-apis --profile lassare-test
```

## Module Unit Tests (Terratest Example)

Create `infrastructure/test/dynamodb_test.go`:

```go
package test

import (
    "testing"
    "github.com/gruntwork-io/terratest/modules/terraform"
    "github.com/stretchr/testify/assert"
)

func TestDynamoDBModule(t *testing.T) {
    terraformOptions := terraform.WithDefaultRetryableErrors(t, &terraform.Options{
        TerraformDir: "../modules/dynamodb",
        Vars: map[string]interface{}{
            "table_name":  "lassare-test",
            "environment": "test",
        },
    })

    defer terraform.Destroy(t, terraformOptions)
    terraform.InitAndApply(t, terraformOptions)

    // Verify outputs
    tableName := terraform.Output(t, terraformOptions, "table_name")
    assert.Equal(t, "lassare-test", tableName)
}
```

Run tests:
```bash
cd infrastructure/test
go test -v -timeout 30m
```

## Performance Testing

### Test DynamoDB Query Performance

```python
# test_dynamodb_performance.py
import boto3
import time

dynamodb = boto3.resource('dynamodb')
table = dynamodb.Table('lassare-main-dev')

# Test GSI2 query (timeout monitoring)
start = time.time()
response = table.query(
    IndexName='GSI2',
    KeyConditionExpression='GSI2PK = :pk AND GSI2SK < :sk',
    ExpressionAttributeValues={
        ':pk': 'STATUS#pending',
        ':sk': 'EXPIRES#2025-10-27T14:30:00Z'
    }
)
elapsed = time.time() - start

print(f"Query latency: {elapsed*1000:.2f}ms")
print(f"Items returned: {len(response['Items'])}")
assert elapsed < 0.1, "Query too slow!"  # Should be <100ms
```

### Test API Gateway Latency

```bash
# Install Apache Bench
brew install apache-bench  # macOS

# Test API endpoint
ab -n 1000 -c 10 -H "Authorization: Bearer test-token" \
   https://your-api-id.execute-api.us-east-1.amazonaws.com/v1/health

# Expected:
# - 95th percentile < 500ms (NFR-003)
# - No errors
# - Consistent latency
```

### Load Testing with Artillery

```bash
# Install Artillery
npm install -g artillery

# Create load test config (artillery-config.yml)
cat > artillery-config.yml <<EOF
config:
  target: https://your-api-endpoint
  phases:
    - duration: 60
      arrivalRate: 10
      name: Warm up
    - duration: 300
      arrivalRate: 50
      name: Sustained load
scenarios:
  - name: "Pause request"
    flow:
      - post:
          url: "/v1/pause"
          headers:
            Authorization: "Bearer {{token}}"
          json:
            title: "Test Request"
            description: "Load test"
            assignees: ["test@example.com"]
EOF

# Run load test
artillery run artillery-config.yml
```

## CI/CD Integration

### GitHub Actions Example

Create `.github/workflows/terraform-test.yml`:

```yaml
name: Terraform Validation

on:
  pull_request:
    paths:
      - 'infrastructure/**'

jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3

      - uses: hashicorp/setup-terraform@v2
        with:
          terraform_version: 1.5.0

      - name: Validate DynamoDB module
        run: |
          cd infrastructure/modules/dynamodb
          terraform init -backend=false
          terraform validate
          terraform fmt -check

      - name: Validate Lambda module
        run: |
          cd infrastructure/modules/lambda
          terraform init -backend=false
          terraform validate
          terraform fmt -check

      - name: Validate API Gateway module
        run: |
          cd infrastructure/modules/api_gateway
          terraform init -backend=false
          terraform validate
          terraform fmt -check

      - name: Plan dev environment
        run: |
          cd infrastructure/envs/dev
          terraform init
          terraform plan
```

## Next Steps After Testing

1. ✅ All validation checks pass
2. ✅ Cost estimates reviewed
3. ✅ Security checklist completed
4. Deploy to dev environment
5. Test deployed resources
6. Monitor CloudWatch metrics
7. Prepare staging deployment
8. Production deployment

## Troubleshooting Resources

- [Terraform Debugging](https://developer.hashicorp.com/terraform/cli/config/environment-variables#tf_log)
- [AWS Provider Issues](https://github.com/hashicorp/terraform-provider-aws/issues)
- [Terratest Documentation](https://terratest.gruntwork.io/)
- [Infracost Documentation](https://www.infracost.io/docs/)
