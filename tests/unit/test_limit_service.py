"""
Unit tests for per-company rate limiting (LimitService).
"""

from unittest.mock import MagicMock

from src.services.limit_service import LimitService


class TestLimitService:
    def test_allows_when_tokens_available(self):
        mock_bucket = MagicMock()
        mock_bucket.check_rate_limit.return_value = (True, None)

        service = LimitService(rate_limit_bucket=mock_bucket, rate_limit_per_minute=60)
        result = service.check_limits("comp_test")

        assert result.allowed is True
        assert result.error_code is None
        mock_bucket.check_rate_limit.assert_called_once_with(
            company_id="comp_test", max_requests=60, window_seconds=60
        )

    def test_blocks_with_retry_after_when_tokens_exhausted(self):
        mock_bucket = MagicMock()
        mock_bucket.check_rate_limit.return_value = (False, 12)

        service = LimitService(rate_limit_bucket=mock_bucket, rate_limit_per_minute=60)
        result = service.check_limits("comp_test")

        assert result.allowed is False
        assert result.error_code == "RATE_LIMIT_EXCEEDED"
        assert result.retry_after == 12
        assert "60/min" in result.reason

    def test_uses_configured_limit(self, monkeypatch):
        from src.utils import config

        settings = config.get_settings()
        monkeypatch.setattr(settings, "rate_limit_per_minute", 120)

        mock_bucket = MagicMock()
        mock_bucket.check_rate_limit.return_value = (True, None)

        LimitService(rate_limit_bucket=mock_bucket).check_limits("comp_test")

        mock_bucket.check_rate_limit.assert_called_once_with(
            company_id="comp_test", max_requests=120, window_seconds=60
        )

    def test_error_fails_open(self):
        mock_bucket = MagicMock()
        mock_bucket.check_rate_limit.side_effect = Exception("DynamoDB error")

        service = LimitService(rate_limit_bucket=mock_bucket, rate_limit_per_minute=60)
        result = service.check_limits("comp_test")

        assert result.allowed is True
