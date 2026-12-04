"""
Audit Log API Endpoints

Provides customer-facing audit log for viewing company activity:
- GET /settings/audit-log - Get activity log for current company
- GET /settings/audit-log/export/csv - Export activity log to CSV

Shows Portal events only (login, config changes, team events).
Gateway events (approval requests, decisions, notifications) are shown in the Requests page.

Authorization: Requires JWT auth

Update customer /settings/audit-log to query real activity data.
"""

import csv
import io
import logging
import re
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.models.activity import ActivityEventType
from portal.backend.src.repositories.activity_repository import ActivityRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["Settings"])

# Repositories
company_repo = CompanyRepository()
activity_repo = ActivityRepository()


# ============================================================================
# Sensitive Data Sanitization for Customer Audit Logs
# ============================================================================

# Patterns for sensitive tokens/keys that should be redacted
SENSITIVE_PATTERNS = [
    re.compile(r"\bsk_live_[a-zA-Z0-9]{24}\b"),  # Stripe secret key
    re.compile(r"\bsk_test_[a-zA-Z0-9]{24}\b"),  # Stripe test key
    re.compile(r"\brk_live_[a-zA-Z0-9]{24}\b"),  # Stripe restricted key
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key
    re.compile(r"\bghp_[a-zA-Z0-9]{36}\b"),  # GitHub PAT
    re.compile(r"\bgho_[a-zA-Z0-9]{36}\b"),  # GitHub OAuth token
    re.compile(r"\bxoxb-[a-zA-Z0-9-]+\b"),  # Slack bot token
    re.compile(r"\bxoxp-[a-zA-Z0-9-]+\b"),  # Slack user token
    re.compile(r"\bBearer\s+[a-zA-Z0-9._-]{20,}\b", re.IGNORECASE),  # Bearer tokens
]

# Query param names that typically contain secrets
SENSITIVE_PARAM_NAMES = {
    "token", "key", "apikey", "api_key", "secret", "password", "auth",
    "authorization", "access_token", "refresh_token", "api-key", "apiToken",
}


def _sanitize_url(url: str) -> str:
    """
    Sanitize a URL by redacting sensitive query parameters.

    Keeps the base URL visible for troubleshooting but redacts auth tokens.

    Example:
        https://hooks.example.com/webhook?token=sk_live_xxx&id=123
        → https://hooks.example.com/webhook?token=[REDACTED]&id=123
    """
    try:
        parsed = urlparse(url)
        if not parsed.query:
            return url

        # Parse query params and redact sensitive ones
        params = parse_qs(parsed.query, keep_blank_values=True)
        sanitized_params = {}

        for key, values in params.items():
            if key.lower() in SENSITIVE_PARAM_NAMES:
                sanitized_params[key] = ["[REDACTED]"]
            else:
                # Check if value looks like a token
                sanitized_values = []
                for val in values:
                    if any(pattern.search(val) for pattern in SENSITIVE_PATTERNS):
                        sanitized_values.append("[REDACTED]")
                    else:
                        sanitized_values.append(val)
                sanitized_params[key] = sanitized_values

        # Rebuild URL with sanitized params
        sanitized_query = urlencode(sanitized_params, doseq=True)
        sanitized_url = urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            sanitized_query,
            parsed.fragment,
        ))
        return sanitized_url

    except Exception:
        # If parsing fails, return original (don't break the audit log)
        return url


def _sanitize_string(value: str) -> str:
    """Sanitize a string by redacting any embedded sensitive tokens."""
    result = value
    for pattern in SENSITIVE_PATTERNS:
        result = pattern.sub("[REDACTED]", result)
    return result


def sanitize_audit_details(details: dict[str, Any]) -> dict[str, Any]:
    """
    Sanitize audit log details for customer-facing display.

    Redacts:
    - API keys/tokens embedded in URLs or strings
    - Sensitive query parameters in webhook URLs

    Preserves:
    - User emails (users configured them, visible in portal)
    - Approver emails/Slack channels (business context)
    - Webhook base URLs (needed for troubleshooting)
    - Project/request IDs
    """
    sanitized = {}

    for key, value in details.items():
        if isinstance(value, str):
            # Check if it looks like a URL
            if value.startswith(("http://", "https://")):
                sanitized[key] = _sanitize_url(value)
            else:
                sanitized[key] = _sanitize_string(value)
        elif isinstance(value, dict):
            # Recursively sanitize nested dicts
            sanitized[key] = sanitize_audit_details(value)
        elif isinstance(value, list):
            # Sanitize list items
            sanitized[key] = [
                sanitize_audit_details(item) if isinstance(item, dict)
                else _sanitize_string(item) if isinstance(item, str)
                else item
                for item in value
            ]
        else:
            sanitized[key] = value

    return sanitized


# ============================================================================
# Enums and Models
# ============================================================================


class ActivityType(str, Enum):
    """Types of activity that can be logged."""

    # Portal events
    LOGIN = "login"
    LOGOUT = "logout"
    CONFIG_CHANGE = "config_change"
    PROJECT_CREATED = "project_created"
    PROJECT_UPDATED = "project_updated"
    PROJECT_DELETED = "project_deleted"
    PROJECT_PROMOTED = "project_promoted"
    WEBHOOK_CREATED = "webhook_created"
    WEBHOOK_UPDATED = "webhook_updated"
    WEBHOOK_DELETED = "webhook_deleted"
    CIRCUIT_BREAKER_RESET = "circuit_breaker_reset"
    TEAM_INVITATION_SENT = "team_invitation_sent"
    TEAM_INVITATION_CANCELLED = "team_invitation_cancelled"
    TEAM_MEMBER_JOINED = "team_member_joined"
    TEAM_MEMBER_REMOVED = "team_member_removed"
    TEAM_ROLE_CHANGED = "team_role_changed"
    API_KEY_CREATED = "api_key_created"
    API_KEY_REVOKED = "api_key_revoked"
    MFA_ENABLED = "mfa_enabled"
    MFA_DISABLED = "mfa_disabled"
    PASSWORD_CHANGED = "password_changed"
    EMAIL_VERIFIED = "email_verified"
    SETTINGS_UPDATED = "settings_updated"

    # Company events
    COMPANY_UPDATED = "company_updated"
    SLACK_CONNECTED = "slack_connected"
    SLACK_DISCONNECTED = "slack_disconnected"
    CHANNEL_CONFIG_UPDATED = "channel_config_updated"

    # Approver events
    APPROVER_CREATED = "approver_created"
    APPROVER_UPDATED = "approver_updated"
    APPROVER_VERIFICATION_SENT = "approver_verification_sent"
    APPROVER_VERIFIED = "approver_verified"
    APPROVER_VERIFICATION_REVOKED = "approver_verification_revoked"
    APPROVER_REMOVED = "approver_removed"

    # Policy events
    POLICY_CREATED = "policy_created"
    POLICY_UPDATED = "policy_updated"
    POLICY_DELETED = "policy_deleted"

    # Verified email events
    VERIFIED_EMAIL_ADDED = "verified_email_added"
    VERIFIED_EMAIL_REMOVED = "verified_email_removed"

    # Email domain events
    EMAIL_DOMAIN_ADDED = "email_domain_added"
    EMAIL_DOMAIN_VERIFIED = "email_domain_verified"
    EMAIL_DOMAIN_UPDATED = "email_domain_updated"
    EMAIL_DOMAIN_DEFAULT_SET = "email_domain_default_set"
    EMAIL_DOMAIN_DEFAULT_CLEARED = "email_domain_default_cleared"
    EMAIL_DOMAIN_REMOVED = "email_domain_removed"

    # Account closure events
    ACCOUNT_CLOSURE_INITIATED = "account_closure_initiated"
    ACCOUNT_CLOSURE_CANCELLED = "account_closure_cancelled"

    # Teams integration events
    TEAMS_CONNECTED = "teams_connected"
    TEAMS_DISCONNECTED = "teams_disconnected"

    # NOTE: Gateway events (REQUEST_CREATED, REQUEST_DECISION, NOTIFICATION_SENT, etc.)
    # are NOT shown in the Audit Log - they are displayed in the Requests page instead.


# Mapping from Portal ActivityEventType to customer-facing ActivityType
PORTAL_EVENT_TYPE_MAP = {
    # Auth events
    ActivityEventType.LOGIN: ActivityType.LOGIN,
    ActivityEventType.LOGOUT: ActivityType.LOGOUT,
    ActivityEventType.PASSWORD_CHANGED: ActivityType.PASSWORD_CHANGED,
    ActivityEventType.EMAIL_VERIFIED: ActivityType.EMAIL_VERIFIED,
    ActivityEventType.MFA_ENABLED: ActivityType.MFA_ENABLED,
    ActivityEventType.MFA_DISABLED: ActivityType.MFA_DISABLED,
    # Team events
    ActivityEventType.TEAM_INVITATION_SENT: ActivityType.TEAM_INVITATION_SENT,
    ActivityEventType.TEAM_INVITATION_CANCELLED: ActivityType.TEAM_INVITATION_CANCELLED,
    ActivityEventType.TEAM_MEMBER_JOINED: ActivityType.TEAM_MEMBER_JOINED,
    ActivityEventType.TEAM_MEMBER_REMOVED: ActivityType.TEAM_MEMBER_REMOVED,
    ActivityEventType.TEAM_ROLE_CHANGED: ActivityType.TEAM_ROLE_CHANGED,
    # Project events
    ActivityEventType.PROJECT_CREATED: ActivityType.PROJECT_CREATED,
    ActivityEventType.PROJECT_UPDATED: ActivityType.PROJECT_UPDATED,
    ActivityEventType.PROJECT_DELETED: ActivityType.PROJECT_DELETED,
    ActivityEventType.PROJECT_PROMOTED: ActivityType.PROJECT_PROMOTED,
    ActivityEventType.CHANNEL_CONFIG_UPDATED: ActivityType.CHANNEL_CONFIG_UPDATED,
    # Webhook events
    ActivityEventType.WEBHOOK_CREATED: ActivityType.WEBHOOK_CREATED,
    ActivityEventType.WEBHOOK_UPDATED: ActivityType.WEBHOOK_UPDATED,
    ActivityEventType.WEBHOOK_DELETED: ActivityType.WEBHOOK_DELETED,
    ActivityEventType.CIRCUIT_BREAKER_RESET: ActivityType.CIRCUIT_BREAKER_RESET,
    # API Key events
    ActivityEventType.API_KEY_CREATED: ActivityType.API_KEY_CREATED,
    ActivityEventType.API_KEY_REVOKED: ActivityType.API_KEY_REVOKED,
    # Settings events
    ActivityEventType.SETTINGS_UPDATED: ActivityType.SETTINGS_UPDATED,
    # Company events
    ActivityEventType.COMPANY_UPDATED: ActivityType.COMPANY_UPDATED,
    ActivityEventType.SLACK_CONNECTED: ActivityType.SLACK_CONNECTED,
    ActivityEventType.SLACK_DISCONNECTED: ActivityType.SLACK_DISCONNECTED,
    # Approver events
    ActivityEventType.APPROVER_CREATED: ActivityType.APPROVER_CREATED,
    ActivityEventType.APPROVER_UPDATED: ActivityType.APPROVER_UPDATED,
    ActivityEventType.APPROVER_VERIFICATION_SENT: ActivityType.APPROVER_VERIFICATION_SENT,
    ActivityEventType.APPROVER_VERIFIED: ActivityType.APPROVER_VERIFIED,
    ActivityEventType.APPROVER_VERIFICATION_REVOKED: ActivityType.APPROVER_VERIFICATION_REVOKED,
    ActivityEventType.APPROVER_REMOVED: ActivityType.APPROVER_REMOVED,
    # Policy events
    ActivityEventType.POLICY_CREATED: ActivityType.POLICY_CREATED,
    ActivityEventType.POLICY_UPDATED: ActivityType.POLICY_UPDATED,
    ActivityEventType.POLICY_DELETED: ActivityType.POLICY_DELETED,
    # Verified email events
    ActivityEventType.VERIFIED_EMAIL_ADDED: ActivityType.VERIFIED_EMAIL_ADDED,
    ActivityEventType.VERIFIED_EMAIL_REMOVED: ActivityType.VERIFIED_EMAIL_REMOVED,
    # Email domain events
    ActivityEventType.EMAIL_DOMAIN_ADDED: ActivityType.EMAIL_DOMAIN_ADDED,
    ActivityEventType.EMAIL_DOMAIN_VERIFIED: ActivityType.EMAIL_DOMAIN_VERIFIED,
    ActivityEventType.EMAIL_DOMAIN_UPDATED: ActivityType.EMAIL_DOMAIN_UPDATED,
    ActivityEventType.EMAIL_DOMAIN_DEFAULT_SET: ActivityType.EMAIL_DOMAIN_DEFAULT_SET,
    ActivityEventType.EMAIL_DOMAIN_DEFAULT_CLEARED: ActivityType.EMAIL_DOMAIN_DEFAULT_CLEARED,
    ActivityEventType.EMAIL_DOMAIN_REMOVED: ActivityType.EMAIL_DOMAIN_REMOVED,
    # Account closure events
    ActivityEventType.ACCOUNT_CLOSURE_INITIATED: ActivityType.ACCOUNT_CLOSURE_INITIATED,
    ActivityEventType.ACCOUNT_CLOSURE_CANCELLED: ActivityType.ACCOUNT_CLOSURE_CANCELLED,
    # Teams integration events
    ActivityEventType.TEAMS_CONNECTED: ActivityType.TEAMS_CONNECTED,
    ActivityEventType.TEAMS_DISCONNECTED: ActivityType.TEAMS_DISCONNECTED,
}


class AuditLogEntry(BaseModel):
    """Single audit log entry."""

    id: str = Field(..., description="Unique entry ID")
    timestamp: str = Field(..., description="ISO 8601 timestamp")
    activity_type: ActivityType = Field(..., alias="activityType", description="Type of activity")
    user_id: str = Field(..., alias="userId", description="User who performed the action")
    user_email: str = Field(..., alias="userEmail", description="Email of user")
    description: str = Field(..., description="Human-readable description")
    details: dict = Field(default_factory=dict, description="Additional details")
    ip_address: str | None = Field(None, alias="ipAddress", description="IP address if available")

    model_config = {"populate_by_name": True}


class AuditLogResponse(BaseModel):
    """Response for audit log query."""

    entries: list[AuditLogEntry] = Field(..., description="Audit log entries")
    limit: int = Field(..., description="Page size")
    next_token: str | None = Field(None, alias="nextToken", description="Token for next page, null if no more")

    model_config = {"populate_by_name": True}


# ============================================================================
# GET /settings/audit-log - Get Company Audit Log
# ============================================================================


@router.get("/audit-log", response_model=AuditLogResponse)
async def get_audit_log(
    current_user: dict = Depends(get_current_user),
    activity_type: ActivityType | None = Query(None, alias="activityType", description="Filter by activity type"),
    project_id: str | None = Query(None, alias="projectId", description="Filter by project ID"),
    start_date: str | None = Query(None, alias="startDate", description="Start date (ISO 8601)"),
    end_date: str | None = Query(None, alias="endDate", description="End date (ISO 8601)"),
    limit: int = Query(50, ge=1, le=100, description="Page size"),
    next_token: str | None = Query(None, alias="nextToken", description="Pagination token"),
) -> AuditLogResponse:
    """
    Get audit log for current company.

    Shows activity from the last 30 days by default.
    Uses cursor-based pagination (nextToken) for efficient paging.

    Args:
        current_user: Current authenticated user
        activity_type: Filter by specific activity type
        project_id: Filter by project ID
        start_date: Start date for filtering
        end_date: End date for filtering
        limit: Number of entries per page (max 100)
        next_token: Pagination token from previous response

    Returns:
        Audit log entries with nextToken for pagination

    Raises:
        HTTPException 500: If database error
    """
    try:
        company_id = current_user["company_id"]

        # Default date range: last 30 days
        start_dt = None
        end_dt = None
        if start_date:
            start_dt = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
        else:
            start_dt = datetime.now(UTC) - timedelta(days=30)
        if end_date:
            end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        else:
            end_dt = datetime.now(UTC)

        # Determine Portal event type filter if activity_type specified
        portal_event_type = None
        if activity_type:
            for portal_type, act_type in PORTAL_EVENT_TYPE_MAP.items():
                if act_type == activity_type:
                    portal_event_type = portal_type
                    break

        entries: list[AuditLogEntry] = []
        result_next_token: str | None = None

        # Query Portal activity entries with pagination token
        try:
            portal_entries, result_next_token = activity_repo.query_by_company(
                company_id=company_id,
                start_time=start_dt,
                end_time=end_dt,
                event_type=portal_event_type,
                limit=limit,
                next_token=next_token,
            )

            # Convert Portal entries to AuditLogEntry format
            for portal_entry in portal_entries:
                # Map Portal event_type to ActivityType
                mapped_type = PORTAL_EVENT_TYPE_MAP.get(portal_entry.event_type)
                if not mapped_type:
                    continue  # Skip unknown event types

                # If filtering by activity_type and this entry doesn't match, skip
                if activity_type and mapped_type != activity_type:
                    continue

                # If filtering by project_id and this entry doesn't match, skip
                if project_id and portal_entry.project_id != project_id:
                    continue

                # Sanitize details to redact API keys/tokens while preserving useful info
                # Use denormalized project_name from activity record (no lookups needed)
                sanitized_details = sanitize_audit_details({
                    **portal_entry.details,
                    "project_id": portal_entry.project_id,
                    "project_name": portal_entry.project_name,
                    "source": "portal",
                })

                entries.append(
                    AuditLogEntry(
                        id=portal_entry.event_id,
                        timestamp=portal_entry.timestamp,
                        activityType=mapped_type,
                        userId=portal_entry.user_id,
                        userEmail=portal_entry.user_email,
                        description=portal_entry.description,
                        details=sanitized_details,
                        ipAddress=portal_entry.ip_address,
                    )
                )
        except Exception as e:
            logger.warning(f"Failed to query Portal activity entries: {e}")

        logger.info(
            f"Retrieved audit log for company {company_id}",
            extra={
                "company_id": company_id,
                "activity_type": activity_type.value if activity_type else None,
                "entries_returned": len(entries),
                "has_more": result_next_token is not None,
            },
        )

        return AuditLogResponse(
            entries=entries,
            limit=limit,
            next_token=result_next_token,
        )

    except Exception as e:
        logger.error(f"Failed to get audit log: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve audit log",
            },
        )


# ============================================================================
# GET /settings/audit-log/export/csv - Export Audit Log to CSV
# ============================================================================


@router.get("/audit-log/export/csv")
async def export_audit_log_csv(
    current_user: dict = Depends(get_current_user),
    activity_type: ActivityType | None = Query(None, alias="activityType", description="Filter by activity type"),
    project_id: str | None = Query(None, alias="projectId", description="Filter by project ID"),
    start_date: str | None = Query(None, alias="startDate", description="Start date (ISO 8601)"),
    end_date: str | None = Query(None, alias="endDate", description="End date (ISO 8601)"),
) -> StreamingResponse:
    """
    Export audit log to CSV file.

    Returns up to 10,000 entries matching filters as a downloadable CSV.
    Narrow the filters to export more.
    """
    try:
        company_id = current_user["company_id"]

        # Default date range: last 30 days
        start_dt = None
        end_dt = None
        if start_date:
            start_dt = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
        else:
            start_dt = datetime.now(UTC) - timedelta(days=30)
        if end_date:
            end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        else:
            end_dt = datetime.now(UTC)

        # Determine Portal event type filter if activity_type specified
        portal_event_type = None
        if activity_type:
            for portal_type, act_type in PORTAL_EVENT_TYPE_MAP.items():
                if act_type == activity_type:
                    portal_event_type = portal_type
                    break

        # Paginate through all entries up to 10,000
        all_entries = []
        next_token = None
        max_entries = 10000

        while len(all_entries) < max_entries:
            batch_size = min(500, max_entries - len(all_entries))
            portal_entries, next_token = activity_repo.query_by_company(
                company_id=company_id,
                start_time=start_dt,
                end_time=end_dt,
                event_type=portal_event_type,
                limit=batch_size,
                next_token=next_token,
            )

            for portal_entry in portal_entries:
                # Map Portal event_type to ActivityType
                mapped_type = PORTAL_EVENT_TYPE_MAP.get(portal_entry.event_type)
                if not mapped_type:
                    continue

                # If filtering by activity_type and this entry doesn't match, skip
                if activity_type and mapped_type != activity_type:
                    continue

                # If filtering by project_id and this entry doesn't match, skip
                if project_id and portal_entry.project_id != project_id:
                    continue

                all_entries.append(portal_entry)

                if len(all_entries) >= max_entries:
                    break

            if not next_token or len(all_entries) >= max_entries:
                break

        # Generate CSV
        output = io.StringIO()
        writer = csv.writer(output)

        # Header
        writer.writerow([
            "Timestamp",
            "Activity Type",
            "User ID",
            "User Email",
            "Project ID",
            "Project Name",
            "Description",
            "IP Address",
            "Details",
        ])

        # Data rows
        for entry in all_entries:
            mapped_type = PORTAL_EVENT_TYPE_MAP.get(entry.event_type)
            # Sanitize details before export
            sanitized_details = sanitize_audit_details(entry.details)

            writer.writerow([
                entry.timestamp,
                mapped_type.value if mapped_type else entry.event_type.value,
                entry.user_id,
                entry.user_email,
                entry.project_id or "",
                entry.project_name or "",
                entry.description,
                entry.ip_address or "",
                str(sanitized_details),
            ])

        output.seek(0)

        logger.info(
            f"Exported {len(all_entries)} audit log entries to CSV for company {company_id}",
            extra={
                "company_id": company_id,
                "activity_type": activity_type.value if activity_type else None,
                "entries_exported": len(all_entries),
            },
        )

        filename = f"audit-log-export-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.csv"

        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    except Exception as e:
        logger.error(f"Failed to export audit log: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to export audit log",
            },
        )
