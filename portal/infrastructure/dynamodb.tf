# DynamoDB Table for Lassare Customer Portal
# Single-table design with company_id-based partition keys for multi-tenancy isolation

resource "aws_dynamodb_table" "portal" {
  name         = "lassare-portal-${var.environment}"
  billing_mode = "PAY_PER_REQUEST" # On-demand for MVP, switch to provisioned for production scale
  hash_key     = "PK"
  range_key    = "SK"

  # Primary key attributes
  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  # GSI1: UserLookup - Find user by Cognito user_id
  attribute {
    name = "GSI1PK"
    type = "S"
  }

  attribute {
    name = "GSI1SK"
    type = "S"
  }

  # GSI2: APIKeyLookup - Validate API keys
  attribute {
    name = "GSI2PK"
    type = "S"
  }

  attribute {
    name = "GSI2SK"
    type = "S"
  }

  # GSI3: InvitationLookup - Validate invitation tokens
  attribute {
    name = "GSI3PK"
    type = "S"
  }

  attribute {
    name = "GSI3SK"
    type = "S"
  }

  # GSI1: User lookup by Cognito user_id
  global_secondary_index {
    name            = "GSI1"
    hash_key        = "GSI1PK"
    range_key       = "GSI1SK"
    projection_type = "ALL"
  }

  # GSI2: API key validation
  global_secondary_index {
    name            = "GSI2"
    hash_key        = "GSI2PK"
    range_key       = "GSI2SK"
    projection_type = "ALL"
  }

  # GSI3: Invitation token validation
  global_secondary_index {
    name            = "GSI3"
    hash_key        = "GSI3PK"
    range_key       = "GSI3SK"
    projection_type = "ALL"
  }

  # GSI4: Project activity queries
  # Enables efficient time-range queries for project-level audit logs
  # GSI4PK: PROJECT#{project_id}
  # GSI4SK: {timestamp} (ISO format for chronological sorting)
  attribute {
    name = "GSI4PK"
    type = "S"
  }

  attribute {
    name = "GSI4SK"
    type = "S"
  }

  global_secondary_index {
    name            = "GSI4"
    hash_key        = "GSI4PK"
    range_key       = "GSI4SK"
    projection_type = "ALL"
  }

  # TTL for auto-expiring invitations
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  # Point-in-time recovery for data protection
  point_in_time_recovery {
    enabled = true
  }

  # Server-side encryption at rest
  # Using AWS-owned encryption (default when no SSE block specified)
  # This is free and doesn't incur KMS API call costs
  # AWS-managed KMS keys (aws/dynamodb) cost ~$0.03/10k API calls
  #
  # To enable KMS encryption (if needed for compliance):
  # server_side_encryption {
  #   enabled     = true
  #   kms_key_arn = null  # Uses AWS-managed key (aws/dynamodb)
  # }

  # Tags for cost tracking and organization
  tags = {
    Name        = "lassare-portal-${var.environment}"
    Environment = var.environment
    Feature     = "002-customer-portal"
    ManagedBy   = "Terraform"
    Purpose     = "Configuration storage and user management"
  }
}

# Output table name for Lambda environment variables
output "portal_table_name" {
  description = "DynamoDB table name for portal backend"
  value       = aws_dynamodb_table.portal.name
}

output "portal_table_arn" {
  description = "DynamoDB table ARN for IAM policies"
  value       = aws_dynamodb_table.portal.arn
}
