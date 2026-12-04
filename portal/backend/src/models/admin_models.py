"""
Admin Pydantic Models

Extracted from admin.py to break circular import with admin_service.py
"""

from pydantic import BaseModel, Field


class CompanySummary(BaseModel):
    """Company summary for admin list view."""

    company_id: str = Field(..., description="Company unique identifier")
    company_name: str = Field(..., description="Company display name")
    owner_email: str = Field(..., description="Primary contact email")
    created_at: str = Field(..., description="Registration timestamp (ISO 8601)")
    status: str = Field(..., description="Account status: active, suspended, pending_closure")

    # Resource counts
    user_count: int = Field(default=0, description="Number of users in company")
    active_webhooks: int = Field(default=0, description="Number of configured webhooks")

    # Health indicators
    dlq_entries: int = Field(default=0, description="Pending DLQ entries")
    circuit_breaker_open: bool = Field(default=False, description="Any circuit breakers open")




class CompanyListResponse(BaseModel):
    """Response for company list endpoint."""

    companies: list[CompanySummary] = Field(..., description="List of companies")
    total_count: int = Field(..., description="Total companies in system (never changes)")
    filtered_count: int = Field(..., description="Count after applying search/status filters (for pagination)")
    active_count: int = Field(..., description="Active (non-suspended) companies")



class CompanyDetails(BaseModel):
    """Detailed company information for admin view."""

    # Basic info
    company_id: str
    company_name: str
    owner_email: str
    created_at: str
    status: str
    suspended_at: str | None = None
    suspended_by: str | None = None
    suspension_reason: str | None = None

    # Closure fields (for pending_closure status)
    closure_requested_at: str | None = None
    closure_effective_at: str | None = None
    closure_requested_by: str | None = None
    closure_reason: str | None = None
    days_until_deletion: int | None = None

    # Admin notes (internal notes visible only to admins)
    admin_notes: str | None = Field(
        default=None,
        alias="adminNotes",
        description="Internal notes for admins about this company"
    )

    # Usage
    current_day_count: int = Field(default=0, description="Requests created today (company timezone)")

    # Resources
    total_users: int = 0
    total_projects: int = 0
    total_webhooks: int = 0
    total_api_keys: int = 0

    # Health
    dlq_entries: int = 0
    circuit_breakers_open: list[str] = Field(default_factory=list)
    recent_errors: list[dict] = Field(default_factory=list)

    # Integrations (for debugging and engagement insights)
    slack_connected: bool = Field(default=False, description="Whether Slack is connected")
    slack_workspace_id: str | None = Field(default=None, description="Slack workspace ID")
    teams_connected: bool = Field(default=False, description="Whether Teams is connected")
    teams_tenant_id: str | None = Field(default=None, description="Teams tenant ID")
    email_domains: list[str] = Field(default_factory=list, description="Unique email domains in use (from approver channels)")
    custom_sending_domain: str | None = Field(default=None, description="Company's verified custom email sending domain (from /settings/email)")
    channel_stats: dict = Field(
        default_factory=lambda: {"email": 0, "slack_user": 0, "slack_channel": 0, "system": 0},
        description="Count of each notification channel type"
    )
    approvers_active: int = Field(default=0, description="Active/verified approvers")
    approvers_total: int = Field(default=0, description="Total approvers (including removed)")
    api_keys_active: int = Field(default=0, description="Active API keys")
    api_keys_last_used: str | None = Field(default=None, description="Most recent API key usage")

    # Timezone (for "today" calculations)
    timezone: str = Field(default="UTC", description="Company timezone (IANA format, e.g., 'America/New_York')")

    model_config = {"populate_by_name": True}


class DLQEntry(BaseModel):
    """Dead-letter queue entry for failed webhook delivery."""

    message_id: str = Field(..., description="SQS message ID")
    webhook_id: str = Field(..., description="Webhook that failed")
    company_id: str = Field(..., description="Company owning webhook")
    event_type: str = Field(..., description="Event type (approval.requested, etc.)")
    failed_at: str = Field(..., description="When delivery failed (ISO 8601)")
    failure_count: int = Field(..., description="Number of retry attempts")
    last_error: str = Field(..., description="Last error message")
    payload_preview: str = Field(..., description="First 200 chars of payload")
    can_retry: bool = Field(default=True, description="Whether retry is possible")




class DLQListResponse(BaseModel):
    """Response for DLQ list endpoint."""

    entries: list[DLQEntry] = Field(..., description="DLQ entries")
    total_count: int = Field(..., description="Total entries in DLQ")
    oldest_entry: str | None = Field(default=None, description="Oldest entry timestamp")
    retention_days: int = Field(default=14, description="DLQ retention period")



class DLQRetryRequest(BaseModel):
    """Request to retry DLQ entries."""

    message_ids: list[str] | None = Field(
        default=None, description="Specific message IDs to retry (bulk retry)"
    )
    webhook_id: str | None = Field(default=None, description="Retry all for webhook")
    company_id: str | None = Field(default=None, description="Retry all for company")
    max_retries: int = Field(default=100, ge=1, le=1000, description="Max entries to retry")




class DLQRetryResponse(BaseModel):
    """Response from DLQ retry operation."""

    retried_count: int = Field(..., description="Number of entries retried")
    failed_count: int = Field(default=0, description="Number that failed to requeue")
    message_ids: list[str] = Field(..., description="Retried message IDs")



class DLQPurgeRequest(BaseModel):
    """Request to purge DLQ entries."""

    message_ids: list[str] | None = Field(default=None, description="Specific messages to purge")
    webhook_id: str | None = Field(default=None, description="Purge all for webhook")
    company_id: str | None = Field(default=None, description="Purge all for company")
    older_than_days: int | None = Field(default=None, ge=1, le=14, description="Purge entries older than N days")




class DLQPurgeResponse(BaseModel):
    """Response from DLQ purge operation."""

    purged_count: int = Field(..., description="Number of entries purged")
    message_ids: list[str] = Field(..., description="Purged message IDs")



class SuspendRequest(BaseModel):
    """Request to suspend company account."""

    reason: str = Field(..., min_length=10, max_length=500, description="Suspension reason")
    notify_customer: bool = Field(default=True, description="Send email notification")




class SuspendResponse(BaseModel):
    """Response from suspend operation."""

    company_id: str
    suspended_at: str
    reason: str
    notification_sent: bool



class UnsuspendRequest(BaseModel):
    """Request to unsuspend company account."""

    notify_customer: bool = Field(default=True, description="Send email notification")




class UnsuspendResponse(BaseModel):
    """Response from unsuspend operation."""

    company_id: str
    unsuspended_at: str
    notification_sent: bool



class ResetCircuitBreakerRequest(BaseModel):
    """Request to reset webhook circuit breaker."""

    reason: str = Field(..., min_length=10, max_length=500, description="Reason for reset")




class ResetCircuitBreakerResponse(BaseModel):
    """Response from circuit breaker reset."""

    webhook_id: str
    reset_at: str
    previous_state: str
    failure_count_cleared: int



class ActivityLogEntry(BaseModel):
    """Company activity log entry."""

    timestamp: str = Field(..., description="Event timestamp (ISO 8601)")
    event_type: str = Field(..., description="Event type (request.created, webhook.delivered, etc.)")
    user_id: str | None = Field(default=None, description="Admin user ID (Cognito sub) - immutable audit reference")
    user_email: str | None = Field(default=None, description="Admin email at time of action")
    resource_type: str = Field(..., description="Resource type (request, webhook, project, etc.)")
    resource_id: str = Field(..., description="Resource identifier")
    action: str = Field(..., description="Action performed (created, updated, deleted, etc.)")
    metadata: dict = Field(default_factory=dict, description="Additional event data")




class ActivityLogResponse(BaseModel):
    """Response for activity logs."""

    company_id: str
    entries: list[ActivityLogEntry]
    total_count: int
    start_date: str
    end_date: str
    next_token: str | None = Field(default=None, description="Cursor for next page of gateway results")



class AuditLogEntry(BaseModel):
    """Admin audit log entry."""

    timestamp: str = Field(..., description="Action timestamp (ISO 8601)")
    admin_user_id: str = Field(..., description="Admin who performed action")
    admin_email: str = Field(..., description="Admin email address")
    action_type: str = Field(..., description="Action type (company_suspend, circuit_breaker_reset, etc.)")
    target_type: str = Field(..., description="Target resource type (company, webhook, etc.)")
    target_id: str = Field(..., description="Target resource ID")
    ip_address: str | None = Field(default=None, description="Source IP address")
    metadata: dict = Field(default_factory=dict, description="Action-specific data (before/after, reason, etc.)")




class AuditLogResponse(BaseModel):
    """Response for audit log."""

    entries: list[AuditLogEntry]
    total_count: int
    start_date: str
    end_date: str


class DashboardStats(BaseModel):
    """Admin dashboard statistics."""

    total_companies: int = Field(..., description="Total number of companies")
    total_users: int = Field(..., description="Total number of users across all companies")
    active_webhooks: int = Field(..., description="Total active webhooks")


class RecentActivity(BaseModel):
    """Recent system activity entry."""

    id: str = Field(..., description="Activity ID")
    timestamp: str = Field(..., description="Activity timestamp (ISO 8601)")
    action_type: str = Field(..., description="Action type (company_suspend, circuit_breaker_reset, etc.)")
    action: str = Field(..., description="Action description")
    company: str = Field(..., description="Company name")
    company_id: str | None = Field(default=None, description="Company ID for linking")
    admin_email: str | None = Field(default=None, description="Admin who performed action")
    status: str = Field(..., description="Status: success, warning, error")


class DashboardActivityResponse(BaseModel):
    """Response for dashboard activity feed."""

    activities: list[RecentActivity] = Field(..., description="Recent activities")
    total_count: int = Field(..., description="Total activities available")


# ============================================================================
# Account Closure Management Models
# ============================================================================


class PendingClosureSummary(BaseModel):
    """Summary of a company with pending closure."""

    company_id: str = Field(..., alias="companyId", description="Company ID")
    company_name: str = Field(..., alias="companyName", description="Company display name")
    closure_requested_at: str = Field(..., alias="closureRequestedAt", description="When closure was requested")
    closure_effective_at: str = Field(..., alias="closureEffectiveAt", description="When deletion will occur")
    days_until_deletion: int = Field(..., alias="daysUntilDeletion", description="Days remaining until permanent deletion")
    requested_by_email: str = Field(..., alias="requestedByEmail", description="Email of admin who requested")
    user_count: int = Field(..., alias="userCount", description="Number of users in company")

    model_config = {"populate_by_name": True}


class PendingClosuresResponse(BaseModel):
    """Response for pending closures list."""

    closures: list[PendingClosureSummary] = Field(..., description="List of pending closures")
    total_count: int = Field(..., alias="totalCount", description="Total pending closures")

    model_config = {"populate_by_name": True}


class AdminCancelClosureRequest(BaseModel):
    """Request to cancel closure by admin."""

    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for cancelling closure (min 10 chars)",
    )


class AdminCancelClosureResponse(BaseModel):
    """Response after admin cancels closure."""

    message: str = Field(default="Closure cancelled by admin")
    company_id: str = Field(..., alias="companyId")
    company_name: str = Field(..., alias="companyName")
    status: str = Field(default="active", description="New company status")

    model_config = {"populate_by_name": True}


class AdminExtendClosureRequest(BaseModel):
    """Request to extend closure grace period."""

    new_effective_date: str = Field(
        ...,
        alias="newEffectiveDate",
        description="New deletion date (ISO 8601, max 90 days from original request)",
    )
    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for extending grace period",
    )

    model_config = {"populate_by_name": True}


class AdminExtendClosureResponse(BaseModel):
    """Response after extending closure."""

    message: str = Field(default="Grace period extended")
    company_id: str = Field(..., alias="companyId")
    company_name: str = Field(..., alias="companyName")
    previous_effective_at: str = Field(..., alias="previousEffectiveAt")
    new_effective_at: str = Field(..., alias="newEffectiveAt")
    days_until_deletion: int = Field(..., alias="daysUntilDeletion")

    model_config = {"populate_by_name": True}


class AdminExpediteDeleteRequest(BaseModel):
    """Request to expedite deletion."""

    gdpr_acknowledgment: bool = Field(
        ...,
        alias="gdprAcknowledgment",
        description="Acknowledgment that this is for GDPR erasure request",
    )
    reason: str = Field(
        default="gdpr_erasure_request",
        max_length=500,
        description="Reason for expedited deletion",
    )

    model_config = {"populate_by_name": True}


class AdminExpediteDeleteResponse(BaseModel):
    """Response after expedited deletion."""

    message: str = Field(default="Company permanently deleted")
    company_id: str = Field(..., alias="companyId")
    deleted_at: str = Field(..., alias="deletedAt")

    model_config = {"populate_by_name": True}


class AdminInitiateClosureRequest(BaseModel):
    """Request to initiate account closure by admin."""

    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for initiating closure (min 10 chars)",
    )
    grace_period_days: int = Field(
        default=30,
        alias="gracePeriodDays",
        ge=1,
        le=90,
        description="Days before permanent deletion (1-90, default 30)",
    )

    model_config = {"populate_by_name": True}


class AdminInitiateClosureResponse(BaseModel):
    """Response after admin initiates closure."""

    message: str = Field(default="Account closure initiated")
    company_id: str = Field(..., alias="companyId")
    company_name: str = Field(..., alias="companyName")
    closure_effective_at: str = Field(..., alias="closureEffectiveAt")
    days_until_deletion: int = Field(..., alias="daysUntilDeletion")

    model_config = {"populate_by_name": True}


# ============================================================================
# Admin Notes
# ============================================================================


class AdminNotesRequest(BaseModel):
    """Request to update admin notes for a company."""

    notes: str | None = Field(
        default=None,
        max_length=5000,
        description="Internal admin notes (set to null or empty string to clear)",
    )

    model_config = {"populate_by_name": True}


class AdminNotesResponse(BaseModel):
    """Response after updating admin notes."""

    company_id: str = Field(..., alias="companyId")
    admin_notes: str | None = Field(..., alias="adminNotes")
    updated_at: str = Field(..., alias="updatedAt")

    model_config = {"populate_by_name": True}


# ============================================================================
# User Management
# ============================================================================


class CompanyUserSummary(BaseModel):
    """Summary of a user in a company."""

    user_id: str = Field(..., alias="userId")
    email: str = Field(...)
    display_name: str | None = Field(default=None, alias="displayName")
    role: str = Field(..., description="User role: admin, developer, member, coder")
    created_at: str = Field(..., alias="createdAt")
    last_login_at: str | None = Field(default=None, alias="lastLoginAt")
    status: str = Field(default="active", description="User status: active, disabled")
    is_owner: bool = Field(default=False, alias="isOwner", description="Whether user is company owner")

    model_config = {"populate_by_name": True}


class CompanyUsersResponse(BaseModel):
    """Response for company users list."""

    users: list[CompanyUserSummary] = Field(...)
    total_count: int = Field(..., alias="totalCount")

    model_config = {"populate_by_name": True}


class ForcePasswordResetResponse(BaseModel):
    """Response after forcing password reset."""

    user_id: str = Field(..., alias="userId")
    email: str = Field(...)
    message: str = Field(default="Password reset email sent")

    model_config = {"populate_by_name": True}


class TransferOwnershipRequest(BaseModel):
    """Request to transfer company ownership."""

    new_owner_user_id: str = Field(
        ...,
        alias="newOwnerUserId",
        description="User ID of the new owner (must be existing member)",
    )
    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for ownership transfer",
    )

    model_config = {"populate_by_name": True}


class TransferOwnershipResponse(BaseModel):
    """Response after ownership transfer."""

    company_id: str = Field(..., alias="companyId")
    previous_owner_id: str = Field(..., alias="previousOwnerId")
    previous_owner_email: str = Field(..., alias="previousOwnerEmail")
    new_owner_id: str = Field(..., alias="newOwnerId")
    new_owner_email: str = Field(..., alias="newOwnerEmail")
    transferred_at: str = Field(..., alias="transferredAt")

    model_config = {"populate_by_name": True}


class DisableUserRequest(BaseModel):
    """Request to disable/enable user."""

    disabled: bool = Field(..., description="True to disable, False to enable")
    reason: str = Field(
        ...,
        min_length=10,
        max_length=500,
        description="Reason for status change",
    )


class DisableUserResponse(BaseModel):
    """Response after disabling/enabling user."""

    user_id: str = Field(..., alias="userId")
    email: str = Field(...)
    status: str = Field(..., description="New status: active or disabled")
    updated_at: str = Field(..., alias="updatedAt")

    model_config = {"populate_by_name": True}
