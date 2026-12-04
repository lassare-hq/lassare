# API Gateway REST API Module

Terraform module for creating API Gateway REST API with Lambda proxy integration for Lassare Gateway.

## Features

- REST API with Lambda proxy integration
- CloudWatch logging and metrics
- Request/response throttling
- Optional custom domain with ACM certificate
- Optional WAF integration
- Optional API caching
- X-Ray tracing support
- CloudWatch alarms for errors and latency

## Usage

### Basic API Gateway

```hcl
module "api_gateway" {
  source = "../../modules/api_gateway"

  api_name        = "lassare-api-dev"
  api_description = "Lassare Gateway REST API - Dev"
  environment     = "dev"
  stage_name      = "v1"

  # Lambda integration
  lambda_function_name = module.api_handler.function_name
  lambda_invoke_arn    = module.api_handler.function_invoke_arn

  # Logging
  logging_level     = "INFO"
  log_retention_days = 14
  metrics_enabled    = true

  # Throttling
  throttling_burst_limit = 5000
  throttling_rate_limit  = 10000

  # Alarms
  create_alarms       = true
  alarm_sns_topic_arn = aws_sns_topic.alerts.arn

  tags = {
    Project = "lassare"
  }
}
```

### API Gateway with Custom Domain

```hcl
module "api_gateway" {
  source = "../../modules/api_gateway"

  api_name        = "lassare-api-prod"
  environment     = "prod"
  stage_name      = "v1"

  lambda_function_name = module.api_handler.function_name
  lambda_invoke_arn    = module.api_handler.function_invoke_arn

  # Custom domain
  custom_domain_name   = "api.lassare.com"
  acm_certificate_arn  = aws_acm_certificate.api.arn
  base_path            = "" # Root path

  # Enable X-Ray tracing
  enable_xray_tracing = true

  # Enable caching
  caching_enabled   = true
  cache_ttl_seconds = 300

  tags = {
    Project = "lassare"
  }
}

# Route53 record for custom domain
resource "aws_route53_record" "api" {
  zone_id = aws_route53_zone.main.zone_id
  name    = "api.lassare.com"
  type    = "A"

  alias {
    name                   = module.api_gateway.custom_domain_regional_domain
    zone_id                = module.api_gateway.custom_domain_regional_zone_id
    evaluate_target_health = false
  }
}
```

### API Gateway with WAF

```hcl
module "api_gateway" {
  source = "../../modules/api_gateway"

  api_name    = "lassare-api-prod"
  environment = "prod"

  lambda_function_name = module.api_handler.function_name
  lambda_invoke_arn    = module.api_handler.function_invoke_arn

  # WAF protection
  waf_web_acl_arn = aws_wafv2_web_acl.api.arn

  tags = {
    Project = "lassare"
  }
}
```

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|----------|
| api_name | REST API name | string | - | yes |
| environment | Environment name | string | - | yes |
| lambda_function_name | Lambda function name | string | - | yes |
| lambda_invoke_arn | Lambda invoke ARN | string | - | yes |
| stage_name | Stage name | string | v1 | no |
| logging_level | Logging level | string | INFO | no |
| throttling_burst_limit | Burst limit | number | 5000 | no |
| throttling_rate_limit | Rate limit (req/s) | number | 10000 | no |
| custom_domain_name | Custom domain | string | null | no |
| acm_certificate_arn | ACM certificate ARN | string | null | no |
| waf_web_acl_arn | WAF Web ACL ARN | string | null | no |

## Outputs

| Name | Description |
|------|-------------|
| api_id | REST API ID |
| api_arn | REST API ARN |
| api_endpoint | Invoke URL |
| execution_arn | Execution ARN |
| custom_domain_name | Custom domain name (if configured) |
| custom_domain_regional_domain | Regional domain for Route53 |

## API Gateway Configuration

### Proxy Integration

The module uses Lambda proxy integration with:
- `{proxy+}` path for all API routes
- `ANY` method for all HTTP methods
- Request/response passed through to Lambda unchanged

### CloudWatch Logging

Access logs include:
- Request ID
- Source IP
- HTTP method and path
- Status code
- Response length
- Latency
- Error messages

### Throttling

Default limits (configurable):
- **Burst**: 5,000 requests
- **Rate**: 10,000 requests/second

Exceeded requests return HTTP 429 Too Many Requests.

### Caching

Optional caching (disabled by default):
- Cache GET requests by path and query parameters
- Configurable TTL (default: 300 seconds)
- Cache size: 0.5 GB (smallest tier)

## CloudWatch Alarms

The module creates the following alarms (if `create_alarms = true`):

- **4xx Errors**: Triggered when 4xx errors exceed threshold (default: 50 in 5 minutes)
- **5xx Errors**: Triggered when 5xx errors exceed threshold (default: 10 in 5 minutes)
- **Latency**: Triggered when average latency exceeds threshold (default: 1000ms)

## Integration with Lambda

The module automatically:
1. Creates Lambda permission for API Gateway to invoke the function
2. Configures proxy integration for all paths
3. Sets timeout to 29 seconds (Lambda max)

## Custom Domain Setup

To use a custom domain:

1. Create ACM certificate in the same region
2. Validate the certificate
3. Pass `custom_domain_name` and `acm_certificate_arn`
4. Create Route53 A record pointing to `custom_domain_regional_domain`

## Notes

- **Endpoint Type**: Default is REGIONAL (better latency, lower cost)
- **Stage**: Default is "v1" (can version API with multiple stages)
- **Binary Media Types**: Configured for file uploads
- **Compression**: Responses >1KB are compressed (saves bandwidth)
- **Logs**: Retained for 14 days by default (adjust for production)
