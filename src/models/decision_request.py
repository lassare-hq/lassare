from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DecisionRequest(BaseModel):
    """
    Represents a decision request that requires human input.

    Phase 3 fields include urgency-based timing, PII tracking, and callback configuration.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    request_id: str = Field(..., alias="requestId")
    project_id: str = Field(..., alias="projectId")
    project_name: str | None = Field(
        default=None,
        alias="projectName",
        description="Denormalized project name for audit/history display (captured at creation time)",
    )
    environment: str | None = Field(
        default=None,
        description="Denormalized environment (staging/production) for audit/history display",
    )
    company_id: str = Field(..., alias="companyId")

    # Request content
    title: str | None = Field(default=None, description="Request title (max 100 chars)")
    description: str | None = Field(default=None, description="Request description (max 500 chars)")
    context_payload: dict[str, Any] = Field(
        ..., alias="contextPayload", description="Arbitrary domain data, encrypted at rest, PII redacted in logs"
    )

    # Status tracking
    # pending: Waiting for decision
    # approved: Request was approved
    # rejected: Request was rejected
    # expired: Timeout, no response received
    # failed: Undeliverable (all delivery attempts failed, no escalation possible)
    # cancelled: User/admin cancelled the request
    # answered: Ask tool question was answered (Feature 004)
    status: Literal["pending", "approved", "rejected", "expired", "failed", "cancelled", "answered"]

    # Urgency and timing
    urgency: Literal["critical", "standard", "extended"] = Field(
        default="standard",
        description="Determines timeout and escalation timing: critical(10min), standard(2.5hr), extended(48hr)",
    )
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp")
    expires_at: str = Field(..., alias="expiresAt", description="ISO 8601 timestamp")
    reminder_at: str | None = Field(
        default=None, alias="reminderAt", description="ISO 8601 timestamp for reminder (None for critical urgency)"
    )
    escalate_at: str = Field(..., alias="escalateAt", description="ISO 8601 timestamp calculated from urgency")

    # Decision tracking
    decided_by: str | None = Field(
        default=None, alias="decidedBy", description="Email or slack_user ID of person who made decision"
    )
    decided_at: str | None = Field(
        default=None, alias="decidedAt", description="ISO 8601 timestamp when decision was made"
    )
    rejection_comment: str | None = Field(
        default=None, alias="rejectionComment", description="Optional comment provided when rejecting (max 1000 chars)"
    )

    # PII and security
    pii_fields: list[str] | None = Field(
        default=None,
        alias="piiFields",
        description="Optional list of payload keys containing PII for selective redaction",
    )

    # Escalation
    fallback_approver: str | None = Field(
        default=None,
        alias="fallbackApprover",
        description="Secondary approver for escalation: email:user@example.com, slack:C1234567890, or slack_user:U1234567890",
    )

    # Policy-based routing
    policy_id: str | None = Field(
        default=None,
        alias="policyId",
        description="Policy ID from Portal's Approver Directory (references PROJECT#{project_id}/POLICY#{policy_id})",
    )

    # Agent callbacks
    callback_url: str | None = Field(
        default=None, alias="callbackUrl", description="URL to receive decision/expiry notifications"
    )
    callback_secret: str | None = Field(
        default=None,
        alias="callbackSecret",
        description="HMAC secret for callback signature, encrypted in DynamoDB via KMS",
    )
    callback_events: list[Literal["decided", "expired"]] | None = Field(
        default=["decided", "expired"],
        alias="callbackEvents",
        description="Events to notify: defaults to both decided and expired",
    )

    # WebSocket connection
    connection_id: str | None = Field(
        default=None,
        alias="connectionId",
        description="WebSocket connection ID for pushing decision back to agent (None if using REST polling or callbacks)",
    )

    # Notification tracking (for request history display)
    notification_channels: list[str] | None = Field(
        default=None,
        alias="notificationChannels",
        description="List of channels notifications were sent to, e.g. ['email:user@example.com', 'slack:#channel']",
    )

    # Timeout monitoring tracking
    reminder_sent: bool = Field(
        default=False,
        alias="reminderSent",
        description="Flag indicating reminder has been sent (prevents duplicate reminders)",
    )
    escalation_sent: bool = Field(
        default=False,
        alias="escalationSent",
        description="Flag indicating escalation has been triggered (prevents duplicate escalations)",
    )
    escalated_at: str | None = Field(
        default=None,
        alias="escalatedAt",
        description="ISO 8601 timestamp when escalation was triggered",
    )

    # Approver Types & Escalation
    delivery_blocked: bool = Field(
        default=False,
        alias="deliveryBlocked",
        description="True if notification delivery was blocked due to circuit breaker OPEN state",
    )
    failure_reason: str | None = Field(
        default=None,
        alias="failureReason",
        description="Reason for failed status (e.g., 'all_channels_failed', 'webhook_all_retries_failed', 'escalation_failed')",
    )

    # Feature 004: Ask tool Slack message reference (for timeout updates)
    ask_slack_channel: str | None = Field(
        default=None,
        alias="askSlackChannel",
        description="Slack channel ID where ask DM was sent (for timeout message updates)",
    )
    ask_slack_ts: str | None = Field(
        default=None,
        alias="askSlackTs",
        description="Slack message timestamp for ask DM (for timeout message updates)",
    )
    ask_slack_user_id: str | None = Field(
        default=None,
        alias="askSlackUserId",
        description="Slack user ID who received the ask DM (for timeout token lookup)",
    )
    ask_slack_token_encrypted: str | None = Field(
        default=None,
        alias="askSlackTokenEncrypted",
        description="Encrypted Slack user token for timeout message updates (same token used to send DM)",
    )
    ask_message_cleanup: str | None = Field(
        default="daily",
        alias="askMessageCleanup",
        description="When to delete answered ask messages: never, immediate, hourly, daily (default: daily)",
    )
    ask_timezone: str | None = Field(
        default="UTC",
        alias="askTimezone",
        description="Company timezone for daily cleanup (next midnight in this timezone)",
    )
    ask_cleanup_after: str | None = Field(
        default=None,
        alias="askCleanupAfter",
        description="ISO timestamp when the Slack message should be deleted by hourly cleanup job",
    )
