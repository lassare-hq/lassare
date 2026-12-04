# Lassare Gateway Infrastructure

Terraform infrastructure-as-code for Lassare Gateway AWS deployment.

## Structure

```
infrastructure/
├── modules/           # Reusable Terraform modules
│   ├── dynamodb/     # DynamoDB single-table module
│   ├── lambda/       # Lambda function module
│   ├── api_gateway/  # API Gateway REST API module
│   ├── iam/          # IAM roles and policies (future)
│   ├── sqs/          # SQS queues (future)
│   ├── sns/          # SNS topics (future)
│   └── secrets_manager/ # Secrets Manager (future)
├── envs/             # Environment-specific configurations
│   ├── dev/          # Development environment
│   ├── staging/      # Staging environment
│   └── prod/         # Production environment
└── README.md         # This file
```

## Modules

### DynamoDB Module

Single-table design for all Lassare data with:
- GSI1 for project/company/user relationships
- GSI2 for timeout monitoring (critical)
- KMS encryption, PITR, TTL support

**Usage**: See `modules/dynamodb/README.md`

### Lambda Module

Lambda functions with:
- Python 3.11 runtime
- CloudWatch logging
- IAM roles and policies
- Optional VPC, DLQ, Function URL
- X-Ray tracing support

**Usage**: See `modules/lambda/README.md`

### API Gateway Module

REST API with Lambda proxy integration:
- CloudWatch logging and metrics
- Request/response throttling
- Optional custom domain
- Optional WAF integration
- Optional caching

**Usage**: See `modules/api_gateway/README.md`

## Deployment

### Prerequisites

1. **Install Terraform**: Version >= 1.0
2. **AWS Credentials**: Configure AWS CLI with appropriate credentials
3. **Backend Setup** (optional): Create S3 bucket and DynamoDB table for remote state

### Deploy Dev Environment

```bash
# Navigate to dev environment
cd infrastructure/envs/dev

# Initialize Terraform
terraform init

# Review plan
terraform plan

# Apply changes
terraform apply
```

### Deploy Staging/Prod

```bash
# Copy dev configuration as starting point
cp -r envs/dev envs/staging

# Adjust variables in envs/staging/main.tf
# - Change environment to "staging"
# - Increase throttling limits
# - Enable custom domain
# - Add WAF integration

# Deploy
cd envs/staging
terraform init
terraform apply
```

## Environment Configuration

### Dev Environment

- **Billing Mode**: PAY_PER_REQUEST (on-demand)
- **Throttling**: 1,000 burst / 500 req/s
- **Log Retention**: 7 days
- **Alarms**: Enabled (configure SNS topic)
- **X-Ray**: Enabled for debugging

### Staging Environment (Recommended)

- **Billing Mode**: PAY_PER_REQUEST
- **Throttling**: 5,000 burst / 5,000 req/s
- **Log Retention**: 14 days
- **Alarms**: Enabled with SNS notifications
- **Custom Domain**: Optional
- **WAF**: Recommended

### Production Environment (Recommended)

- **Billing Mode**: PAY_PER_REQUEST (or PROVISIONED for predictable workload)
- **Throttling**: 10,000 burst / 10,000 req/s (adjust based on expected load)
- **Log Retention**: 30-90 days
- **Alarms**: Enabled with SNS + PagerDuty integration
- **Custom Domain**: Required (api.lassare.com)
- **WAF**: Required for DDoS protection
- **Caching**: Consider enabling for frequently accessed endpoints
- **Multi-Region**: Consider replication for disaster recovery

## State Management

### Local State (Dev)

Default configuration uses local state. Suitable for single developer.

### Remote State (Team/Prod)

For team collaboration and production:

1. **Create S3 Backend**:
```bash
aws s3 mb s3://lassare-terraform-state
aws s3api put-bucket-versioning \
  --bucket lassare-terraform-state \
  --versioning-configuration Status=Enabled
```

2. **Create DynamoDB Lock Table**:
```bash
aws dynamodb create-table \
  --table-name lassare-terraform-locks \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST
```

3. **Configure Backend** in `main.tf`:
```hcl
terraform {
  backend "s3" {
    bucket         = "lassare-terraform-state"
    key            = "dev/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "lassare-terraform-locks"
  }
}
```

## Cost Estimation

### Dev Environment (10K requests/month)

- **DynamoDB**: ~$5/month (on-demand)
- **Lambda**: ~$0.50/month (512MB, 30s avg duration)
- **API Gateway**: ~$0.04/month
- **CloudWatch Logs**: ~$2/month (7-day retention)
- **Total**: ~$7.50/month

### Production (100K requests/month)

- **DynamoDB**: ~$50/month
- **Lambda**: ~$5/month
- **API Gateway**: ~$0.40/month
- **CloudWatch**: ~$10/month (30-day retention)
- **WAF**: ~$5/month
- **Data Transfer**: ~$10/month
- **Total**: ~$80/month

## Security Considerations

1. **KMS Encryption**: Use customer-managed keys for production
2. **IAM Policies**: Follow least-privilege principle
3. **Secrets Manager**: Store all sensitive credentials
4. **VPC**: Consider VPC for Lambda if accessing private resources
5. **WAF**: Enable for production to prevent common attacks
6. **CloudTrail**: Enable for audit logging

## Monitoring & Alarms

Create SNS topic for alarms:

```bash
aws sns create-topic --name lassare-alerts-dev

# Subscribe email
aws sns subscribe \
  --topic-arn arn:aws:sns:us-east-1:ACCOUNT_ID:lassare-alerts-dev \
  --protocol email \
  --notification-endpoint your-email@example.com
```

Update `alarm_sns_topic_arn` variables in environment configurations.

## Troubleshooting

### Terraform Init Fails

```bash
# Clear cached providers
rm -rf .terraform
terraform init
```

### Lambda Deployment Package Not Found

Build the deployment package first:
```bash
cd src
pip install -r requirements.txt -t package/
cd package
zip -r ../../dist/api_handler.zip .
cd ..
zip -g ../dist/api_handler.zip -r .
```

### API Gateway Returns 403

Check Lambda execution role has correct permissions and API Gateway has permission to invoke Lambda.

## Next Steps

1. **Deploy Dev Environment**: Test basic infrastructure
2. **Build Lambda Package**: Create deployment packages
3. **Deploy Functions**: Upload Lambda code
4. **Test API**: Verify endpoints work
5. **Setup Monitoring**: Configure CloudWatch dashboards
6. **Deploy Staging**: Prepare for production
7. **Load Testing**: Validate performance targets
8. **Deploy Production**: Go live!

## References

- [Terraform AWS Provider](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
- [AWS Lambda Best Practices](https://docs.aws.amazon.com/lambda/latest/dg/best-practices.html)
- [API Gateway Best Practices](https://docs.aws.amazon.com/apigateway/latest/developerguide/best-practices.html)
- [DynamoDB Best Practices](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/best-practices.html)
