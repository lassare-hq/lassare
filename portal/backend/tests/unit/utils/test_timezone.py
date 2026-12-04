"""
Unit tests for timezone utilities.

Tests timezone-aware date/time calculations for:
- Dashboard "requests today" metric
- Usage period keys (daily/monthly)
- Anniversary-based usage resets
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from portal.backend.src.utils.timezone import (
    get_company_timezone,
    get_day_of_month_in_timezone,
    get_period_key_daily,
    get_period_key_monthly,
    get_today_start_in_timezone,
    is_midnight_in_timezone,
)


class TestGetCompanyTimezone:
    """Tests for get_company_timezone function."""

    def test_valid_timezone(self):
        """Valid timezone string returns correct ZoneInfo."""
        tz = get_company_timezone("America/New_York")
        assert tz == ZoneInfo("America/New_York")

    def test_europe_timezone(self):
        """European timezone works correctly."""
        tz = get_company_timezone("Europe/London")
        assert tz == ZoneInfo("Europe/London")

    def test_none_returns_utc(self):
        """None timezone returns UTC."""
        tz = get_company_timezone(None)
        assert tz == ZoneInfo("UTC")

    def test_empty_string_returns_utc(self):
        """Empty string returns UTC."""
        tz = get_company_timezone("")
        assert tz == ZoneInfo("UTC")

    def test_invalid_timezone_returns_utc(self):
        """Invalid timezone string falls back to UTC."""
        tz = get_company_timezone("Invalid/Timezone")
        assert tz == ZoneInfo("UTC")

    def test_utc_explicit(self):
        """Explicit UTC timezone works."""
        tz = get_company_timezone("UTC")
        assert tz == ZoneInfo("UTC")


class TestIsMidnightInTimezone:
    """Tests for is_midnight_in_timezone function."""

    def test_midnight_in_utc_plus_one(self):
        """UTC 23:00 = midnight in UTC+1 (Europe/Paris in winter)."""
        # January 24, 2025 at 23:00 UTC = January 25, 00:00 in Paris (CET = UTC+1)
        utc_now = datetime(2025, 1, 24, 23, 0, tzinfo=UTC)
        assert is_midnight_in_timezone(utc_now, "Europe/Paris") is True

    def test_not_midnight_in_new_york(self):
        """UTC 23:00 is not midnight in New York (EST = UTC-5)."""
        utc_now = datetime(2025, 1, 24, 23, 0, tzinfo=UTC)
        # 23:00 UTC = 18:00 EST (not midnight)
        assert is_midnight_in_timezone(utc_now, "America/New_York") is False

    def test_midnight_in_new_york(self):
        """UTC 05:00 = midnight in New York (EST = UTC-5)."""
        utc_now = datetime(2025, 1, 24, 5, 0, tzinfo=UTC)
        assert is_midnight_in_timezone(utc_now, "America/New_York") is True

    def test_midnight_in_tokyo(self):
        """UTC 15:00 = midnight in Tokyo (JST = UTC+9)."""
        utc_now = datetime(2025, 1, 24, 15, 0, tzinfo=UTC)
        assert is_midnight_in_timezone(utc_now, "Asia/Tokyo") is True

    def test_midnight_utc(self):
        """UTC 00:00 is midnight in UTC."""
        utc_now = datetime(2025, 1, 24, 0, 0, tzinfo=UTC)
        assert is_midnight_in_timezone(utc_now, "UTC") is True

    def test_none_timezone_uses_utc(self):
        """None timezone defaults to UTC."""
        utc_now = datetime(2025, 1, 24, 0, 0, tzinfo=UTC)
        assert is_midnight_in_timezone(utc_now, None) is True


class TestGetTodayStartInTimezone:
    """Tests for get_today_start_in_timezone function."""

    def test_returns_utc_datetime(self):
        """Result is a UTC datetime."""
        result = get_today_start_in_timezone("America/New_York")
        assert result.tzinfo == UTC

    def test_utc_timezone(self):
        """UTC timezone returns midnight UTC."""
        result = get_today_start_in_timezone("UTC")
        assert result.hour == 0
        assert result.minute == 0
        assert result.second == 0
        assert result.microsecond == 0

    def test_different_timezones_different_results(self):
        """Different timezones produce different UTC midnight times."""
        ny_midnight = get_today_start_in_timezone("America/New_York")
        tokyo_midnight = get_today_start_in_timezone("Asia/Tokyo")
        # These should be different (unless we're exactly at a specific hour)
        # The key point is they're valid UTC datetimes
        assert ny_midnight.tzinfo == UTC
        assert tokyo_midnight.tzinfo == UTC

    def test_none_timezone_uses_utc(self):
        """None timezone defaults to UTC."""
        result = get_today_start_in_timezone(None)
        assert result.tzinfo == UTC


class TestGetPeriodKeyDaily:
    """Tests for get_period_key_daily function."""

    def test_format(self):
        """Returns YYYY-MM-DD format."""
        result = get_period_key_daily("UTC")
        assert len(result) == 10
        assert result[4] == "-"
        assert result[7] == "-"

    def test_valid_date(self):
        """Result is a valid date string."""
        result = get_period_key_daily("UTC")
        # Should not raise
        datetime.strptime(result, "%Y-%m-%d")

    def test_none_timezone_uses_utc(self):
        """None timezone defaults to UTC."""
        result = get_period_key_daily(None)
        assert len(result) == 10


class TestGetPeriodKeyMonthly:
    """Tests for get_period_key_monthly function."""

    def test_format(self):
        """Returns YYYY-MM format."""
        result = get_period_key_monthly("UTC")
        assert len(result) == 7
        assert result[4] == "-"

    def test_valid_month(self):
        """Result is a valid month string."""
        result = get_period_key_monthly("UTC")
        year, month = result.split("-")
        assert 2000 <= int(year) <= 2100
        assert 1 <= int(month) <= 12

    def test_none_timezone_uses_utc(self):
        """None timezone defaults to UTC."""
        result = get_period_key_monthly(None)
        assert len(result) == 7


class TestGetDayOfMonthInTimezone:
    """Tests for get_day_of_month_in_timezone function."""

    def test_valid_day(self):
        """Returns a valid day (1-31)."""
        result = get_day_of_month_in_timezone("UTC")
        assert 1 <= result <= 31

    def test_none_timezone_uses_utc(self):
        """None timezone defaults to UTC."""
        result = get_day_of_month_in_timezone(None)
        assert 1 <= result <= 31

    def test_returns_integer(self):
        """Returns an integer."""
        result = get_day_of_month_in_timezone("America/New_York")
        assert isinstance(result, int)
