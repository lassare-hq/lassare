"""
UsageMetrics Model

Represents aggregated API usage statistics by time period.

Table Design (per data-model.md Entity #8):
- PK: COMPANY#{company_id}
- SK: USAGE#{period}  (e.g., "2025-01-09" daily, "2025-01" monthly)

Aggregation Strategy:
- Updated via DynamoDB Streams from Company entity
- Daily metrics rolled up into monthly at day end
- Eventual consistency acceptable (p95 < 60s)
"""

from pydantic import BaseModel, Field


class UsageMetrics(BaseModel):
    """
    UsageMetrics model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )
    period: str = Field(
        ...,
        description='Period identifier: "YYYY-MM-DD" (daily) or "YYYY-MM" (monthly)',
    )
    period_type: str = Field(
        ...,
        alias="periodType",
        description='Period type: "daily" | "monthly"',
        pattern="^(daily|monthly)$",
    )

    # Request counts
    total_requests: int = Field(
        default=0,
        alias="totalRequests",
        description="Total API requests in this period",
        ge=0,
    )
    approved_count: int = Field(
        default=0,
        alias="approvedCount",
        description="Approved requests",
        ge=0,
    )
    rejected_count: int = Field(
        default=0,
        alias="rejectedCount",
        description="Rejected requests",
        ge=0,
    )
    pending_count: int = Field(
        default=0,
        alias="pendingCount",
        description="Currently pending requests",
        ge=0,
    )
    expired_count: int = Field(
        default=0,
        alias="expiredCount",
        description="Expired requests",
        ge=0,
    )

    # Webhook metrics
    webhook_deliveries: int = Field(
        default=0,
        alias="webhookDeliveries",
        description="Webhook delivery attempts",
        ge=0,
    )
    webhook_failures: int = Field(
        default=0,
        alias="webhookFailures",
        description="Failed webhook deliveries",
        ge=0,
    )

    # MCP Tool metrics
    mcp_ask_count: int = Field(
        default=0,
        alias="mcpAskCount",
        description="MCP ask tool invocations",
        ge=0,
    )
    mcp_pause_count: int = Field(
        default=0,
        alias="mcpPauseCount",
        description="MCP pause_for_human tool invocations",
        ge=0,
    )
    mcp_questions_answered: int = Field(
        default=0,
        alias="mcpQuestionsAnswered",
        description="Questions answered via MCP ask tool",
        ge=0,
    )

    # Timestamps
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="First request timestamp in this period (ISO 8601)",
    )
    updated_at: str = Field(
        ...,
        alias="updatedAt",
        description="Last update timestamp (ISO 8601)",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "companyId": "comp_test123",
                    "period": "2025-01-11",
                    "periodType": "daily",
                    "totalRequests": 247,
                    "approvedCount": 189,
                    "rejectedCount": 42,
                    "pendingCount": 12,
                    "expiredCount": 4,
                    "webhookDeliveries": 231,
                    "webhookFailures": 3,
                    "createdAt": "2025-01-11T00:05:23Z",
                    "updatedAt": "2025-01-11T23:58:45Z",
                },
                {
                    "companyId": "comp_test123",
                    "period": "2025-01",
                    "periodType": "monthly",
                    "totalRequests": 7420,
                    "approvedCount": 5678,
                    "rejectedCount": 1234,
                    "pendingCount": 321,
                    "expiredCount": 187,
                    "webhookDeliveries": 7232,
                    "webhookFailures": 98,
                    "createdAt": "2025-01-01T00:00:12Z",
                    "updatedAt": "2025-01-11T23:59:59Z",
                },
            ]
        }
