# Production Deployment Scripts

Automated helper scripts for deploying Lassare Gateway v0.1.0 to production.

## Overview

These scripts streamline the production deployment process with:
- Prerequisites validation
- Interactive setup wizards
- Safety checks and confirmations
- Comprehensive logging
- Error handling with rollback guidance

## Scripts

### 1. verify-production-prerequisites.sh

**Purpose**: Validates all requirements before production deployment

**Usage**:
```bash
./infrastructure/scripts/verify-production-prerequisites.sh
```

**What it checks**:
- AWS credentials and permissions
- AWS Secrets Manager secrets (JWT, Slack, SendGrid)
- ACM certificate status and validity
- SES email verification and sending quota
- Terraform configuration files
- Git repository state (tag, uncommitted changes)
- Route53 hosted zone (optional)

**Exit codes**:
- `0`: All prerequisites met
- `1`: One or more critical checks failed

**Example output**:
```
=== Lassare Gateway - Production Prerequisites Check ===

=== 1. AWS Credentials ===
✅ PASS: AWS credentials valid
ℹ️  INFO: Account: 123456789012
ℹ️  INFO: Identity: arn:aws:iam::123456789012:user/admin

=== 2. AWS Secrets Manager ===
✅ PASS: JWT secret exists (lassare/prod/jwt-secret)
⚠️  WARN: Slack credentials not configured (optional)
...

=== Summary ===
✅ Passed:  12
⚠️  Warnings: 2
❌ Failed:  0

✅ PASS: All critical prerequisites met
Ready for production deployment!
```

---

### 2. setup-production-secrets.sh

**Purpose**: Interactive wizard for creating AWS Secrets Manager secrets

**Usage**:
```bash
./infrastructure/scripts/setup-production-secrets.sh
```

**What it does**:
1. Generates secure JWT secret (32-byte random hex)
2. Prompts for Slack credentials (optional)
3. Prompts for SendGrid API key (optional)
4. Creates/updates secrets in AWS Secrets Manager
5. Lists all production secrets

**Secrets created**:
- `lassare/prod/jwt-secret` (required)
- `lassare/prod/slack-credentials` (optional)
- `lassare/prod/sendgrid-api-key` (optional)

**Interactive prompts**:
- Confirms before overwriting existing secrets
- Allows skipping optional integrations
- Validates inputs before submission

**Example session**:
```bash
$ ./infrastructure/scripts/setup-production-secrets.sh

=== Lassare Gateway - Production Secrets Setup ===

This script will create the following secrets in AWS Secrets Manager:
  1. lassare/prod/jwt-secret
  2. lassare/prod/slack-credentials (optional)
  3. lassare/prod/sendgrid-api-key (optional)

Region: us-east-1
Environment: prod

Checking AWS credentials...
✅ AWS Account: 123456789012

Step 1: JWT Signing Secret (REQUIRED)
Generating secure random JWT secret...
Generated: a4f89b3c2d1e0f5a... (64 characters)

✅ Created secret: lassare/prod/jwt-secret

Step 2: Slack Credentials (OPTIONAL)
Do you want to configure Slack integration now? (y/N): y

Slack Bot Token (xoxb-...): xoxb-1234567890-...
Slack Signing Secret: abc123...

✅ Created secret: lassare/prod/slack-credentials
...
```

---

### 3. deploy-production.sh

**Purpose**: Orchestrates safe production infrastructure deployment

**Usage**:
```bash
./infrastructure/scripts/deploy-production.sh
```

**What it does**:
1. Runs prerequisites check
2. Verifies git state (warns if not on v0.1.0 tag)
3. Initializes Terraform
4. Generates Terraform plan
5. Shows resource change summary
6. Requires explicit confirmation ("DEPLOY")
7. Applies Terraform changes
8. Verifies critical resources
9. Checks DNS propagation
10. Logs all output to timestamped log file

**Safety features**:
- Multiple confirmation prompts
- Warns before deleting resources
- Requires typing "DEPLOY" for final confirmation
- Comprehensive logging to `/tmp/lassare-prod-deployment-*.log`
- Validates critical resources post-deployment

**Interactive prompts**:
```bash
⚠️  WARNING: You are about to deploy to PRODUCTION

This will create/modify the following resources:
  - API Gateway REST API (api.lassare.com)
  - Lambda functions (handler + notification-worker)
  - DynamoDB table (lassare-main-prod)
  - S3 bucket (lassare-attachments-prod)
  - IAM roles and policies
  - CloudWatch log groups
  - Route53 records (if hosted zone exists)

Are you sure you want to proceed? (yes/no): yes

...

Terraform plan summary:
  Resources to create: 15
  Resources to update: 0
  Resources to delete: 0

Ready to apply Terraform changes to PRODUCTION
Type 'DEPLOY' to proceed: DEPLOY

...

=== Deployment Complete ===
✅ Lassare Gateway v0.1.0 deployed to production
```

**Artifacts created**:
- Deployment log: `/tmp/lassare-prod-deployment-YYYYMMDD-HHMMSS.log`
- Terraform outputs: `/tmp/lassare-prod-outputs-YYYYMMDD-HHMMSS.txt`

---

## Deployment Workflow

### Recommended Order

1. **Verify prerequisites**:
   ```bash
   ./infrastructure/scripts/verify-production-prerequisites.sh
   ```
   Fix any failed checks before proceeding.

2. **Create secrets** (first-time only):
   ```bash
   ./infrastructure/scripts/setup-production-secrets.sh
   ```
   Follow interactive prompts to configure secrets.

3. **Deploy infrastructure**:
   ```bash
   ./infrastructure/scripts/deploy-production.sh
   ```
   Review plan carefully and confirm deployment.

4. **Deploy application code**:
   ```bash
   # Trigger GitHub Actions workflow
   git push origin v0.1.0

   # Or manually deploy Lambda code
   cd infrastructure/envs/prod
   sam deploy --guided
   ```

5. **Verify deployment**:
   ```bash
   # Health check
   curl https://api.lassare.com/health

   # Check Lambda logs
   aws logs tail /aws/lambda/lassare-api-prod-handler --follow --region us-east-1
   ```

### Alternative: Manual Deployment

See [PRODUCTION-DEPLOYMENT.md](../../docs/deployment/PRODUCTION-DEPLOYMENT.md) for detailed manual deployment instructions.

---

## Troubleshooting

### Prerequisites check fails

**Issue**: `verify-production-prerequisites.sh` exits with errors

**Solution**:
- Review failed checks in output
- For missing secrets: Run `setup-production-secrets.sh`
- For ACM certificate issues: Verify certificate status in AWS Console
- For SES verification: Run `aws ses verify-email-identity --email-address notifications@lassare.com --region us-east-1`

### Terraform plan shows unexpected changes

**Issue**: `deploy-production.sh` shows resources to delete or unexpected updates

**Solution**:
- Review terraform plan output carefully
- Check if `.tfstate` file is out of sync
- Verify `terraform.tfvars` values match expected configuration
- Cancel deployment and investigate changes before proceeding

### DNS not resolving after deployment

**Issue**: `dig api.lassare.com` returns no results

**Solution**:
- Wait 5-10 minutes for DNS propagation
- If Route53 hosted zone doesn't exist, manually create DNS records:
  ```bash
  # Get API Gateway regional domain
  terraform output api_gateway_custom_domain_name

  # Create CNAME record in your DNS provider:
  # Name: api.lassare.com
  # Type: CNAME
  # Value: <api-gateway-regional-domain-name>
  ```

### Lambda functions not created

**Issue**: Lambda functions missing after deployment

**Solution**:
- Infrastructure deployment creates empty Lambda functions
- Application code deployment is separate (via GitHub Actions)
- Push code to trigger deployment:
  ```bash
  git push origin v0.1.0
  ```

---

## Environment Variables

These scripts use the following defaults:
- `REGION="us-east-1"`
- `ENV="prod"`
- `CERT_ARN="arn:aws:acm:us-east-1:123456789012:certificate/a4e1b919-c90f-49a2-afd8-32b3f9462b32"`
- `CUSTOM_DOMAIN="api.lassare.com"`

To override defaults, edit the script variables directly or set environment variables before running.

---

## Requirements

### System Requirements
- Bash 4.0+
- AWS CLI v2
- Terraform 1.5+
- Git 2.0+
- OpenSSL (for secret generation)
- dig/nslookup (for DNS verification)

### AWS Permissions

Required IAM permissions:
- `secretsmanager:CreateSecret`
- `secretsmanager:UpdateSecret`
- `secretsmanager:DescribeSecret`
- `acm:DescribeCertificate`
- `ses:ListVerifiedEmailAddresses`
- `ses:GetSendQuota`
- `route53:ListHostedZones`
- `lambda:GetFunction`
- `dynamodb:DescribeTable`
- Plus Terraform permissions for resource creation

See `infrastructure/iam/` for detailed IAM policy definitions.

---

## Version

**Scripts Version**: 0.1.0
**Lassare Gateway Version**: 0.1.0
**Last Updated**: 2025-10-31

---

## Support

For issues or questions:
- Production deployment guide: [PRODUCTION-DEPLOYMENT.md](../../docs/deployment/PRODUCTION-DEPLOYMENT.md)
- Troubleshooting: [docs/troubleshooting.md](../../docs/troubleshooting.md)
- Infrastructure code: [infrastructure/envs/prod/](../envs/prod/)
