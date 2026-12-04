"""
DynamoDB Single-Table Schema Design for Lassare Gateway

This module documents the single-table design patterns, key structures, and GSI configurations
used throughout the repository layer. All repository implementations MUST follow these patterns.

"""

from enum import Enum
from typing import TypedDict


class EntityType(str, Enum):
    """All entity types stored in the single table."""

    DECISION_REQUEST = "DecisionRequest"
    HUMAN_APPROVER = "HumanApprover"
    AUDIT_ENTRY = "AuditEntry"
    COMPANY_SETTINGS = "CompanySettings"  # Legacy - use Portal for company config
    PROJECT_SETTINGS = "ProjectSettings"  # Legacy - use Portal for project config
    WEBHOOK = "Webhook"
    WEBHOOK_CIRCUIT_STATE = "WebhookCircuitState"
    EMAIL_SUPPRESSION = "EmailSuppression"
    SLACK_WORKSPACE_AUTH = "SlackWorkspaceAuth"
    RATE_LIMIT_COUNTER = "RateLimitCounter"


class KeyPattern:
    """
    DynamoDB key patterns for single-table design.

    All entities use compound keys with specific prefixes to enable efficient queries
    and prevent key collisions.
    """

    # Primary Key Patterns
    @staticmethod
    def decision_request_pk(request_id: str) -> str:
        """PK for DecisionRequest entity."""
        return f"REQ#{request_id}"

    @staticmethod
    def decision_request_sk() -> str:
        """SK for DecisionRequest metadata."""
        return "METADATA"

    @staticmethod
    def human_approver_sk(user_id: str) -> str:
        """SK for HumanApprover entity (under DecisionRequest PK)."""
        return f"APPROVER#{user_id}"

    @staticmethod
    def audit_entry_sk(timestamp: str) -> str:
        """SK for AuditEntry (under DecisionRequest PK)."""
        return f"AUDIT#{timestamp}"

    @staticmethod
    def company_settings_pk(company_id: str) -> str:
        """PK for CompanySettings entity."""
        return f"COMP#{company_id}"

    @staticmethod
    def company_settings_sk() -> str:
        """SK for CompanySettings."""
        return "SETTINGS"

    @staticmethod
    def project_settings_pk(project_id: str) -> str:
        """PK for ProjectSettings entity."""
        return f"PROJ#{project_id}"

    @staticmethod
    def project_settings_sk() -> str:
        """SK for ProjectSettings."""
        return "SETTINGS"

    @staticmethod
    def webhook_pk(webhook_id: str) -> str:
        """PK for Webhook entity."""
        return f"WEBHOOK#{webhook_id}"

    @staticmethod
    def webhook_sk() -> str:
        """SK for Webhook metadata."""
        return "METADATA"

    @staticmethod
    def webhook_circuit_sk() -> str:
        """SK for WebhookCircuitState (under Webhook PK)."""
        return "CIRCUIT"

    @staticmethod
    def email_suppression_pk(email_address: str) -> str:
        """PK for EmailSuppression entity."""
        return f"EMAIL#{email_address}"

    @staticmethod
    def email_suppression_sk() -> str:
        """SK for EmailSuppression."""
        return "SUPPRESSION"

    @staticmethod
    def slack_workspace_pk(workspace_id: str) -> str:
        """PK for SlackWorkspaceAuth entity."""
        return f"SLACK#{workspace_id}"

    @staticmethod
    def slack_workspace_sk() -> str:
        """SK for SlackWorkspaceAuth."""
        return "AUTH"

    @staticmethod
    def rate_limit_pk(workspace_id: str) -> str:
        """PK for RateLimitCounter entity."""
        return f"RATELIMIT#{workspace_id}"

    @staticmethod
    def rate_limit_sk(minute_timestamp: str) -> str:
        """SK for RateLimitCounter (minute-level granularity)."""
        return f"COUNTER#{minute_timestamp}"

    # GSI1 Key Patterns (Project/User/Company Relationships)
    @staticmethod
    def gsi1_project_pk(project_id: str) -> str:
        """GSI1PK for querying all requests in a project."""
        return f"PROJ#{project_id}"

    @staticmethod
    def gsi1_request_sk(timestamp: str) -> str:
        """GSI1SK for sorting requests by creation time."""
        return f"REQ#{timestamp}"

    @staticmethod
    def gsi1_company_pk(company_id: str) -> str:
        """GSI1PK for querying all resources in a company."""
        return f"COMP#{company_id}"

    @staticmethod
    def gsi1_project_sk(project_id: str) -> str:
        """GSI1SK for sorting projects."""
        return f"PROJ#{project_id}"

    @staticmethod
    def gsi1_webhook_sk(created_at: str) -> str:
        """GSI1SK for sorting webhooks by creation time."""
        return f"WEBHOOK#{created_at}"

    @staticmethod
    def gsi1_slack_workspace_sk(workspace_id: str) -> str:
        """GSI1SK for Slack workspace."""
        return f"SLACK#{workspace_id}"

    @staticmethod
    def gsi1_user_pk(user_id: str) -> str:
        """GSI1PK for querying all approvals for a user."""
        return f"USER#{user_id}"

    @staticmethod
    def gsi1_approver_sk(request_id: str) -> str:
        """GSI1SK for approver records."""
        return f"REQ#{request_id}"

    # GSI2 Key Patterns (Timeout Monitoring - CRITICAL for TimeoutService)
    @staticmethod
    def gsi2_status_pk(status: str) -> str:
        """
        GSI2PK for timeout monitoring queries.

        Example: "STATUS#pending" for finding pending requests.
        """
        return f"STATUS#{status}"

    @staticmethod
    def gsi2_expires_sk(expires_at: str) -> str:
        """
        GSI2SK for sorting by expiry time.

        Args:
            expires_at: ISO 8601 timestamp (e.g., "2025-10-27T14:30:00Z")

        Returns:
            GSI2SK value (e.g., "EXPIRES#2025-10-27T14:30:00Z")

        Note:
            Used by TimeoutService to find requests where expires_at < now.
            For reminder_at and escalate_at checks, service filters in-memory.
        """
        return f"EXPIRES#{expires_at}"


class GSIConfig:
    """
    Global Secondary Index configurations.

    The table uses two GSIs for different query patterns:
    - GSI1: Relationship queries (projects, users, companies)
    - GSI2: Timeout monitoring (CRITICAL for TimeoutService)
    """

    # Index Names
    GSI1_NAME = "GSI1"
    GSI2_NAME = "GSI2"

    # GSI1: Project/User/Company Relationships
    GSI1_PK = "GSI1PK"
    GSI1_SK = "GSI1SK"

    # GSI2: Timeout Monitoring (CRITICAL)
    GSI2_PK = "GSI2PK"
    GSI2_SK = "GSI2SK"


class TableConfig:
    """DynamoDB table configuration."""

    # Table Name (from environment config)
    # Default: "lassare-main"
    # Override via DYNAMODB_TABLE_NAME environment variable

    # Primary Key Attributes
    PARTITION_KEY = "PK"
    SORT_KEY = "SK"

    # Entity Type Attribute
    ENTITY_TYPE = "EntityType"

    # Common Attributes
    COMPANY_ID = "company_id"
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"

    # TTL Attribute (for auto-expiration)
    TTL_ATTRIBUTE = "ttl"


class DynamoDBItem(TypedDict, total=False):
    """
    Base structure for all DynamoDB items in the single table.

    All entities MUST include PK, SK, and EntityType.
    Additional attributes are entity-specific.
    """

    PK: str
    SK: str
    EntityType: str
    GSI1PK: str | None
    GSI1SK: str | None
    GSI2PK: str | None
    GSI2SK: str | None
    ttl: int | None  # Unix timestamp for TTL expiration


# Query Pattern Constants
class QueryPatterns:
    """
    Common query patterns used across repositories.

    These constants document the standard ways to query the table.
    """

    # Get single item by primary key
    GET_DECISION_REQUEST = "PK = REQ#{request_id} AND SK = METADATA"
    GET_COMPANY_SETTINGS = "PK = COMP#{company_id} AND SK = SETTINGS"  # Legacy
    GET_PROJECT_SETTINGS = "PK = PROJ#{project_id} AND SK = SETTINGS"  # Legacy
    GET_WEBHOOK = "PK = WEBHOOK#{webhook_id} AND SK = METADATA"

    # Query items under a partition key
    GET_AUDIT_TRAIL = "PK = REQ#{request_id} AND begins_with(SK, 'AUDIT#')"
    GET_APPROVERS = "PK = REQ#{request_id} AND begins_with(SK, 'APPROVER#')"

    # GSI1 Queries (Relationships)
    GET_REQUESTS_BY_PROJECT = "GSI1: GSI1PK = PROJ#{project_id}"
    GET_RESOURCES_BY_COMPANY = "GSI1: GSI1PK = COMP#{company_id}"
    GET_WEBHOOKS_BY_COMPANY = "GSI1: GSI1PK = COMP#{company_id} AND begins_with(GSI1SK, 'WEBHOOK#')"
    GET_APPROVALS_BY_USER = "GSI1: GSI1PK = USER#{user_id}"

    # GSI2 Queries (Timeout Monitoring - CRITICAL)
    GET_PENDING_REQUESTS_EXPIRING_BEFORE = "GSI2: GSI2PK = STATUS#pending AND GSI2SK < EXPIRES#{timestamp}"


# Multi-Tenancy Enforcement
class MultiTenancyRules:
    """
    Multi-tenancy rules that MUST be enforced by all repositories.

    All data is partitioned by company_id to ensure tenant isolation.
    """

    RULE_1 = "All repository methods MUST accept company_id parameter"
    RULE_2 = "All queries MUST filter results by company_id"
    RULE_3 = "All write operations MUST validate company_id matches JWT claim"
    RULE_4 = "Cross-tenant access MUST raise ForbiddenError (403)"

    @staticmethod
    def validate_tenant_match(item_company_id: str, jwt_company_id: str) -> None:
        """
        Validate that an item's company_id matches the JWT claim.

        Args:
            item_company_id: The company_id from the DynamoDB item
            jwt_company_id: The company_id from the JWT token

        Raises:
            ForbiddenError: If company_ids don't match (cross-tenant access)
        """
        if item_company_id != jwt_company_id:
            from src.utils.exceptions import ForbiddenError

            raise ForbiddenError(
                f"Cross-tenant access denied. Item belongs to company {item_company_id}, "
                f"but JWT claims company {jwt_company_id}"
            )


# Conditional Write Patterns
class ConditionalWrites:
    """
    Conditional write expressions for atomic operations.

    Used to prevent race conditions and ensure data consistency.
    """

    # Atomic Decision Updates (First Response Wins)
    DECISION_MUST_BE_PENDING = "attribute_exists(PK) AND #status = :pending"

    # Prevent Duplicate Creation
    ITEM_MUST_NOT_EXIST = "attribute_not_exists(PK)"

    # Optimistic Locking (version-based)
    VERSION_MUST_MATCH = "#version = :expected_version"


# Index Projection Configuration
class IndexProjections:
    """
    GSI projection types for the two indexes.

    ALL: Project all attributes (used for GSI1 and GSI2)
    """

    GSI1_PROJECTION = "ALL"  # Need full items for relationship queries
    GSI2_PROJECTION = "ALL"  # Need full items for timeout processing


# TTL Configuration (Unix timestamps)
class TTLConfig:
    """
    TTL (Time To Live) configurations for auto-expiring entities.

    TTL values are Unix timestamps (seconds since epoch).
    """

    # WebhookCircuitState: Auto-reset after 24 hours of inactivity
    WEBHOOK_CIRCUIT_TTL_HOURS = 24

    # RateLimitCounter: Auto-expire after 1 minute window
    RATE_LIMIT_TTL_MINUTES = 1

    # EmailSuppression: No TTL (permanent until manually removed)
    EMAIL_SUPPRESSION_TTL = None


# Encryption Configuration
class EncryptionConfig:
    """
    Encryption patterns used in DynamoDB.

    - Table-level: KMS encryption at rest (configured via Terraform)
    - Attribute-level: Specific sensitive fields use additional KMS encryption
    - Secrets Manager: For secrets never stored in DynamoDB
    """

    # Fields using attribute-level KMS encryption
    ENCRYPTED_ATTRIBUTES = ["callback_secret"]

    # Fields containing PII (marked for redaction in logs)
    PII_FIELDS = ["context_payload", "details"]

    # Secrets stored in AWS Secrets Manager (NOT in DynamoDB)
    SECRETS_MANAGER_REFERENCES = [
        "bot_token_arn",  # Slack bot tokens
        "signing_secret_arn",  # Slack signing secrets
        "secret_arn",  # Webhook HMAC secrets
    ]


# Schema Version
SCHEMA_VERSION = "1.0.0"
SCHEMA_LAST_UPDATED = "2025-10-27"


def get_table_name() -> str:
    """
    Get the DynamoDB table name from configuration.

    Returns:
        Table name from environment config (default: "lassare-main")
    """
    from src.utils.config import get_settings

    return get_settings().dynamodb_table_name
