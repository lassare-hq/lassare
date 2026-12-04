"""
Timezone Utilities for Company-Based Time Calculations

Provides timezone-aware date/time calculations for:
- Dashboard "requests today" metric
- Usage period keys (daily/monthly aggregation)
- Anniversary-based usage resets (monthly quota reset)

Uses Python's built-in zoneinfo module (Python 3.9+).
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_company_timezone(timezone_str: str | None) -> ZoneInfo:
    """
    Get ZoneInfo with UTC fallback for invalid/missing timezones.

    Args:
        timezone_str: IANA timezone string (e.g., "America/New_York", "Europe/London")

    Returns:
        ZoneInfo object for the timezone, or UTC if invalid/missing
    """
    if not timezone_str:
        return ZoneInfo("UTC")

    try:
        return ZoneInfo(timezone_str)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def get_today_start_in_timezone(timezone_str: str | None) -> datetime:
    """
    Get midnight of today in company timezone, returned as UTC datetime.

    This is used for "requests today" calculations - we want to count
    requests since midnight in the company's local timezone.

    Args:
        timezone_str: IANA timezone string (e.g., "America/New_York")

    Returns:
        UTC datetime representing midnight in the company's timezone
    """
    tz = get_company_timezone(timezone_str)
    now_local = datetime.now(tz)
    midnight_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    # Convert to UTC for database queries
    return midnight_local.astimezone(UTC)


def get_period_key_daily(timezone_str: str | None) -> str:
    """
    Get YYYY-MM-DD in company timezone.

    Used for daily usage metrics aggregation.

    Args:
        timezone_str: IANA timezone string

    Returns:
        Date string in YYYY-MM-DD format
    """
    tz = get_company_timezone(timezone_str)
    now_local = datetime.now(tz)
    return now_local.strftime("%Y-%m-%d")


def get_period_key_monthly(timezone_str: str | None) -> str:
    """
    Get YYYY-MM in company timezone.

    Used for monthly usage metrics aggregation.

    Args:
        timezone_str: IANA timezone string

    Returns:
        Month string in YYYY-MM format
    """
    tz = get_company_timezone(timezone_str)
    now_local = datetime.now(tz)
    return now_local.strftime("%Y-%m")


def is_midnight_in_timezone(utc_now: datetime, timezone_str: str | None) -> bool:
    """
    Check if current hour is 0 (midnight) in given timezone.

    Used by daily_maintenance to determine if usage reset should
    trigger for a company at their local midnight.

    Args:
        utc_now: Current UTC datetime
        timezone_str: IANA timezone string

    Returns:
        True if it's currently the midnight hour (00:xx) in the timezone
    """
    tz = get_company_timezone(timezone_str)
    local_time = utc_now.astimezone(tz)
    return local_time.hour == 0


def get_day_of_month_in_timezone(timezone_str: str | None) -> int:
    """
    Get current day (1-31) in company timezone.

    Used for anniversary-based reset comparison.

    Args:
        timezone_str: IANA timezone string

    Returns:
        Day of month (1-31)
    """
    tz = get_company_timezone(timezone_str)
    now_local = datetime.now(tz)
    return now_local.day
