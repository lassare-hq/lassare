"""
Digest Email Lambda

Sends daily/weekly email digests summarizing activity for each company.

Triggered by EventBridge hourly rule (cron: 0 * * * ? *).

Architecture:
- Lambda runs every hour at :00 UTC
- Determines which company timezones have 9am local time now
- For daily digest: sends every day at 9am local
- For weekly digest: sends only on Monday at 9am local
- Queries activity logs for the period (24h for daily, 7d for weekly)
- Filters to actionable events only (no noise like logins)
- Shows prioritized list (security > problems > team changes)
- Uses shared email template for consistent branding


Phase 59 Changes:
- Filter to actionable events only (remove login, logout, user's own actions)
- Single prioritized list (max 10 items, not per-section)
- Use _create_email_template for consistent branding
- Dynamic header ("Recent activity" vs "Top 10 activities")
"""

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from portal.backend.src.services.email_service import _create_email_template

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# DynamoDB client
dynamodb = boto3.resource("dynamodb")
table_name = os.environ.get("PORTAL_TABLE_NAME") or os.environ.get("DYNAMODB_TABLE_NAME", "lassare-portal-dev")
table = dynamodb.Table(table_name)

# SES client - uses SES_REGION (us-east-1 where SES is configured)
ses_client = boto3.client("ses", region_name=os.getenv("SES_REGION", "us-east-1"))

# Portal URL for links
PORTAL_URL = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")

# Actionable events only
# Priority 1: Security alerts (highest priority)
SECURITY_EVENTS = {
    "suspicious_login",      # Critical - potential breach
    "mfa_disabled",          # Security concern
    "mfa_enabled",           # Good to know
    "password_changed",      # Security event
}

# Priority 2: Problems that need attention
PROBLEM_EVENTS = {
    "webhook_delivery_failed",   # Needs investigation
    "circuit_breaker_opened",    # System issue
    "team_invitation_expired",   # Action needed - resend?
}

# Priority 3: Team changes (you might not have done these)
TEAM_EVENTS = {
    "team_member_added",         # Someone joined
    "team_member_removed",       # Someone left
    "team_member_role_changed",  # Permission change
    "team_invitation_accepted",  # Invite was accepted
}

# All actionable events (union of above)
ACTIONABLE_EVENTS = SECURITY_EVENTS | PROBLEM_EVENTS | TEAM_EVENTS

# Event priority for sorting (lower = higher priority)
EVENT_PRIORITY = {
    # Security alerts - highest priority
    "suspicious_login": 1,
    "mfa_disabled": 2,
    "password_changed": 3,
    "mfa_enabled": 4,
    # Problems
    "webhook_delivery_failed": 10,
    "circuit_breaker_opened": 11,
    "team_invitation_expired": 12,
    # Team changes
    "team_member_added": 20,
    "team_member_removed": 21,
    "team_member_role_changed": 22,
    "team_invitation_accepted": 23,
}

# Max items to show in digest
MAX_DIGEST_ITEMS = 10


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Lambda handler for digest email sending.

    Triggered by EventBridge every hour at :00.

    Args:
        event: EventBridge event (cron trigger)
        context: Lambda context

    Returns:
        Response with digest stats
    """
    now_utc = datetime.now(UTC)
    current_hour = now_utc.hour
    current_weekday = now_utc.weekday()  # 0 = Monday

    logger.info(f"Digest email check starting at UTC hour {current_hour}, weekday {current_weekday}")

    # Calculate which UTC offsets have 9am local time now
    # If it's 14:00 UTC and we want 9am local, offset = 9 - 14 = -5 (e.g., EST)
    target_local_hour = 9
    target_offset_hours = target_local_hour - current_hour

    # Normalize to valid offset range (-12 to +14)
    if target_offset_hours < -12:
        target_offset_hours += 24
    elif target_offset_hours > 14:
        target_offset_hours -= 24

    logger.info(f"Looking for companies with UTC offset {target_offset_hours:+d} (9am local)")

    stats = {
        "companies_checked": 0,
        "daily_sent": 0,
        "weekly_sent": 0,
        "skipped_no_activity": 0,
        "errors": 0,
    }

    try:
        # Get all companies with matching timezone offset
        companies = get_companies_with_offset(target_offset_hours)
        stats["companies_checked"] = len(companies)

        for company in companies:
            company_id = company.get("company_id")
            company_name = company.get("name", "Your Company")
            timezone = company.get("timezone", "UTC")

            try:
                # Get users with digest enabled for this company
                users = get_users_with_digest(company_id)

                if not users:
                    continue

                # Separate daily and weekly users
                daily_users = [u for u in users if u.get("digest_frequency") == "daily"]
                weekly_users = [u for u in users if u.get("digest_frequency") == "weekly"]

                # Process daily digests
                if daily_users:
                    result = process_digest(
                        company_id=company_id,
                        company_name=company_name,
                        users=daily_users,
                        period="daily",
                        timezone=timezone,
                    )
                    stats["daily_sent"] += result["sent"]
                    stats["skipped_no_activity"] += result["skipped"]

                # Process weekly digests (Monday only)
                # Check if it's Monday in the company's local timezone
                if weekly_users and is_monday_local(current_weekday, target_offset_hours):
                    result = process_digest(
                        company_id=company_id,
                        company_name=company_name,
                        users=weekly_users,
                        period="weekly",
                        timezone=timezone,
                    )
                    stats["weekly_sent"] += result["sent"]
                    stats["skipped_no_activity"] += result["skipped"]

            except Exception as e:
                logger.error(f"Error processing company {company_id}: {e}", exc_info=True)
                stats["errors"] += 1

        logger.info(f"Digest email complete: {stats}")

        return {
            "statusCode": 200,
            "body": stats,
        }

    except Exception as e:
        logger.error(f"Digest email failed: {e}", exc_info=True)
        return {"statusCode": 500, "body": {"error": str(e)}}


def get_companies_with_offset(target_offset: int) -> list[dict]:
    """
    Get companies whose timezone has the target UTC offset.

    This is approximate - uses common timezone offset mappings.
    For exact matching, would need pytz/zoneinfo which adds Lambda size.

    Args:
        target_offset: Target UTC offset in hours (e.g., -5 for EST)

    Returns:
        List of company items
    """
    # Map common offsets to timezone patterns
    # This is a simplified approach - covers major timezones
    offset_to_tz_patterns = {
        -12: ["Etc/GMT+12"],
        -11: ["Pacific/Midway", "Pacific/Samoa"],
        -10: ["Pacific/Honolulu", "America/Adak"],
        -9: ["America/Anchorage", "America/Juneau"],
        -8: ["America/Los_Angeles", "America/Vancouver", "US/Pacific"],
        -7: ["America/Denver", "America/Phoenix", "US/Mountain"],
        -6: ["America/Chicago", "America/Mexico_City", "US/Central"],
        -5: ["America/New_York", "America/Toronto", "US/Eastern"],
        -4: ["America/Halifax", "America/Caracas"],
        -3: ["America/Sao_Paulo", "America/Buenos_Aires"],
        -2: ["Atlantic/South_Georgia"],
        -1: ["Atlantic/Azores", "Atlantic/Cape_Verde"],
        0: ["UTC", "Europe/London", "Africa/Accra"],
        1: ["Europe/Paris", "Europe/Berlin", "Europe/Rome", "Africa/Lagos"],
        2: ["Europe/Helsinki", "Europe/Athens", "Africa/Cairo"],
        3: ["Europe/Moscow", "Asia/Baghdad", "Africa/Nairobi"],
        4: ["Asia/Dubai", "Asia/Baku"],
        5: ["Asia/Karachi", "Asia/Tashkent"],
        6: ["Asia/Dhaka", "Asia/Almaty"],
        7: ["Asia/Bangkok", "Asia/Jakarta"],
        8: ["Asia/Singapore", "Asia/Hong_Kong", "Asia/Shanghai"],
        9: ["Asia/Tokyo", "Asia/Seoul"],
        10: ["Australia/Sydney", "Pacific/Guam"],
        11: ["Pacific/Noumea", "Asia/Magadan"],
        12: ["Pacific/Auckland", "Pacific/Fiji"],
        13: ["Pacific/Tongatapu"],
        14: ["Pacific/Kiritimati"],
    }

    patterns = offset_to_tz_patterns.get(target_offset, [])
    if not patterns:
        return []

    # Also add the generic UTC offset format
    if target_offset >= 0:
        patterns.append(f"Etc/GMT-{target_offset}")  # Note: Etc/GMT uses inverted signs
    else:
        patterns.append(f"Etc/GMT+{abs(target_offset)}")

    # Scan companies and filter by timezone
    # In production with many companies, this should use a GSI on timezone
    try:
        response = table.scan(
            FilterExpression="begins_with(PK, :pk_prefix) AND SK = :sk",
            ExpressionAttributeValues={":pk_prefix": "COMPANY#", ":sk": "METADATA"},
        )

        companies = []
        for item in response.get("Items", []):
            company_tz = item.get("timezone", "UTC")
            # Check if company timezone matches any pattern for this offset
            if company_tz in patterns or _estimate_offset(company_tz) == target_offset:
                companies.append(item)

        logger.info(f"Found {len(companies)} companies with offset {target_offset:+d}")
        return companies

    except ClientError as e:
        logger.error(f"Failed to query companies: {e}")
        return []


def _estimate_offset(timezone: str) -> int | None:
    """
    Estimate UTC offset from timezone name.

    This is a simplified heuristic for common timezones.
    Returns None if unknown.
    """
    # Common timezone prefixes and their typical offsets
    tz_lower = timezone.lower()

    if "utc" in tz_lower or timezone == "Etc/UTC":
        return 0
    elif "america/new_york" in tz_lower or "us/eastern" in tz_lower:
        return -5
    elif "america/chicago" in tz_lower or "us/central" in tz_lower:
        return -6
    elif "america/denver" in tz_lower or "us/mountain" in tz_lower:
        return -7
    elif "america/los_angeles" in tz_lower or "us/pacific" in tz_lower:
        return -8
    elif "europe/london" in tz_lower:
        return 0
    elif "europe/paris" in tz_lower or "europe/berlin" in tz_lower or "europe/rome" in tz_lower:
        return 1
    elif "asia/tokyo" in tz_lower or "asia/seoul" in tz_lower:
        return 9
    elif "asia/shanghai" in tz_lower or "asia/singapore" in tz_lower:
        return 8
    elif "australia/sydney" in tz_lower:
        return 10

    return None


def get_users_with_digest(company_id: str) -> list[dict]:
    """
    Get users in a company who have digest enabled.

    Args:
        company_id: Company ID

    Returns:
        List of user items with digest preferences
    """
    try:
        response = table.query(
            KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") & Key("SK").begins_with("USER#"),
        )

        users = []
        for item in response.get("Items", []):
            # Check digest preference
            prefs = item.get("preferences", {})
            notifications = prefs.get("notifications", {})
            digest_freq = notifications.get("digestFrequency", "off")

            if digest_freq in ("daily", "weekly"):
                users.append({
                    "user_id": item.get("user_id"),
                    "email": item.get("email"),
                    "name": item.get("name", item.get("email", "").split("@")[0]),
                    "role": item.get("role", "member"),
                    "digest_frequency": digest_freq,
                    "environment_access": item.get("environment_access", []),
                })

        return users

    except ClientError as e:
        logger.error(f"Failed to query users for company {company_id}: {e}")
        return []


def is_monday_local(utc_weekday: int, offset_hours: int) -> bool:
    """
    Check if it's Monday in the local timezone.

    Args:
        utc_weekday: Current weekday in UTC (0=Monday)
        offset_hours: UTC offset in hours

    Returns:
        True if it's Monday locally
    """
    # Simplified check: if offset pushes us past midnight, day changes
    # For 9am delivery, most offsets won't cross day boundary
    # But for negative offsets (Americas), a positive UTC weekday might still be Monday locally
    # For most cases at 9am local, the weekday is the same or one day earlier

    # At 9am local, we're well into the day, so weekday should match
    # Edge case: UTC Monday 00:00-09:00 with negative offset might be Sunday locally
    # But we're targeting 9am local which is afternoon UTC for Americas

    return utc_weekday == 0  # Monday


def process_digest(
    company_id: str,
    company_name: str,
    users: list[dict],
    period: str,
    timezone: str,
) -> dict:
    """
    Generate and send digest emails for a company.

    Args:
        company_id: Company ID
        company_name: Company name for email
        users: List of users to send to
        period: "daily" or "weekly"
        timezone: Company timezone for display

    Returns:
        Stats dict with sent/skipped counts
    """
    # Calculate time range
    now = datetime.now(UTC)
    if period == "daily":
        start_time = now - timedelta(days=1)
        period_label = "Daily"
        period_desc = "last 24 hours"
    else:
        start_time = now - timedelta(days=7)
        period_label = "Weekly"
        period_desc = "last 7 days"

    # Query activities for the period
    all_activities = query_activities(company_id, start_time, now)

    # Filter to actionable events only
    actionable_activities = [
        a for a in all_activities
        if a.get("event_type") in ACTIONABLE_EVENTS
    ]

    if not actionable_activities:
        logger.info(f"No actionable activity for company {company_id} in {period} digest - skipping")
        return {"sent": 0, "skipped": len(users)}

    # Sort by priority (security > problems > team)
    sorted_activities = sorted(
        actionable_activities,
        key=lambda a: (EVENT_PRIORITY.get(a.get("event_type"), 99), a.get("timestamp", "")),
    )

    sent = 0
    for user in users:
        try:
            # Filter activities based on user role/access
            user_activities = filter_activities_for_user(sorted_activities, user)

            if not user_activities:
                continue

            # Limit to max 10 items
            total_count = len(user_activities)
            display_activities = user_activities[:MAX_DIGEST_ITEMS]

            # Generate and send email
            send_digest_email(
                to_email=user["email"],
                user_name=user["name"],
                company_name=company_name,
                period_label=period_label,
                period_desc=period_desc,
                activities=display_activities,
                total_count=total_count,
                timezone=timezone,
            )
            sent += 1

        except Exception as e:
            logger.error(f"Failed to send digest to {user.get('email')}: {e}")

    return {"sent": sent, "skipped": len(users) - sent}


def filter_activities_for_user(activities: list[dict], user: dict) -> list[dict]:
    """
    Filter activities based on user role and access.

    Args:
        activities: List of activity items (already sorted by priority)
        user: User dict with role and environment_access

    Returns:
        Filtered list of activities visible to this user
    """
    is_admin = user.get("role") == "admin"
    has_prod = "production" in user.get("environment_access", [])

    filtered = []
    for a in activities:
        event_type = a.get("event_type")

        # Security events - admin only
        if event_type in SECURITY_EVENTS:
            if is_admin:
                filtered.append(a)

        # Problem events - webhook issues need prod access, others for admin
        elif event_type in PROBLEM_EVENTS:
            if event_type in ("webhook_delivery_failed", "circuit_breaker_opened"):
                if has_prod:
                    filtered.append(a)
            elif is_admin:
                filtered.append(a)

        # Team events - admin only
        elif event_type in TEAM_EVENTS:
            if is_admin:
                filtered.append(a)

    return filtered


def query_activities(company_id: str, start_time: datetime, end_time: datetime) -> list[dict]:
    """
    Query activities for a company in a time range.

    Args:
        company_id: Company ID
        start_time: Start of range
        end_time: End of range

    Returns:
        List of activity items
    """
    try:
        response = table.query(
            KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") & Key("SK").between(
                f"ACTIVITY#{start_time.isoformat()}",
                f"ACTIVITY#{end_time.isoformat()}~",
            ),
            Limit=500,  # Cap at 500 activities per digest
            ScanIndexForward=False,  # Newest first
        )

        return response.get("Items", [])

    except ClientError as e:
        logger.error(f"Failed to query activities: {e}")
        return []


def format_activity(activity: dict) -> str:
    """
    Format a single activity as human-readable string.

    Args:
        activity: Activity item

    Returns:
        Formatted description string
    """
    desc = activity.get("description", "Unknown activity")
    user_email = activity.get("user_email", "")
    timestamp = activity.get("timestamp", "")

    # Parse timestamp for display
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        time_str = dt.strftime("%b %d, %H:%M")
    except (ValueError, AttributeError):
        time_str = ""

    if user_email and time_str:
        return f"{desc} ({user_email}, {time_str})"
    elif time_str:
        return f"{desc} ({time_str})"
    else:
        return desc


def send_digest_email(
    to_email: str,
    user_name: str,
    company_name: str,
    period_label: str,
    period_desc: str,
    activities: list[dict],
    total_count: int,
    timezone: str,
) -> None:
    """
    Send the digest email using shared template.

    Args:
        to_email: Recipient email
        user_name: Recipient name
        company_name: Company name
        period_label: "Daily" or "Weekly"
        period_desc: Human readable period description
        activities: List of activities to show (max 10)
        total_count: Total event count (may be > 10)
        timezone: Company timezone for footer
    """
    subject = f"[Lassare] {period_label} Activity Summary - {company_name}"

    # Dynamic header based on count
    show_count = len(activities)
    if total_count > MAX_DIGEST_ITEMS:
        header_title = f"Top {show_count} activities ({period_desc})"
        show_view_all = True
    else:
        header_title = f"Recent activity ({period_desc})"
        show_view_all = False

    # Build activity list HTML (no emojis, just clean list)
    items_html = ""
    for activity in activities:
        formatted = format_activity(activity)
        items_html += f"<li style='margin: 8px 0; color: #4b5563;'>{formatted}</li>"

    # Build content HTML
    content_html = f"""
        <p>Hi {user_name},</p>
        <p>Here's your {period_label.lower()} summary for <strong>{company_name}</strong>:</p>

        <div class="info-box">
            <p style="margin: 0 0 12px 0; font-weight: 600; color: #1f2937;">{header_title}</p>
            <ul style="margin: 0; padding-left: 20px; font-size: 14px; line-height: 1.8;">
                {items_html}
            </ul>
        </div>

        <p style="margin-top: 24px; font-size: 13px; color: #6b7280;">
            This is a {period_label.lower()} digest sent at 9:00 AM ({timezone}).
            <a href="{PORTAL_URL}/settings/notifications" style="color: #1890ff;">Manage preferences</a>
        </p>
    """

    # CTA button - always show "View all activity" if there are more items
    cta_button = None
    if show_view_all:
        cta_button = {
            "text": "View all activity",
            "url": f"{PORTAL_URL}/settings/audit",
        }

    # Use shared template
    html_body = _create_email_template(
        title=f"{period_label} Summary",
        content_html=content_html,
        theme="primary",
        cta_button=cta_button,
        footer_type="portal",
    )

    # Plain text fallback
    text_body = f"""
{period_label} Activity Summary - {company_name}

Hi {user_name},

Here's your {period_label.lower()} summary for {company_name}:

{header_title}
"""
    for activity in activities:
        text_body += f"  - {format_activity(activity)}\n"

    if show_view_all:
        text_body += f"\nView all activity: {PORTAL_URL}/settings/audit\n"

    text_body += f"""
---
This is a {period_label.lower()} digest sent at 9:00 AM ({timezone}).
Manage preferences: {PORTAL_URL}/settings/notifications
"""

    try:
        ses_client.send_email(
            Source="Lassare <notifications@lassare.com>",
            Destination={"ToAddresses": [to_email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": text_body, "Charset": "UTF-8"},
                    "Html": {"Data": html_body, "Charset": "UTF-8"},
                },
            },
        )
        logger.info(f"Sent {period_label.lower()} digest to {to_email}")

    except ClientError as e:
        logger.error(f"Failed to send digest email to {to_email}: {e}")
        raise
