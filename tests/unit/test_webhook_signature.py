"""
Unit tests for HMAC webhook signature verification.

Tests the signature parsing and verification functions in webhook_decisions.py:
- parse_signature_header(): Parses X-Lassare-Signature header
- verify_webhook_signature(): Validates HMAC-SHA256 signatures

Test coverage:
- Valid signature with timestamp accepted
- Valid signature without timestamp accepted (when not required)
- Invalid signature rejected
- Expired timestamp rejected
- Missing timestamp rejected (when required)
- Constant-time comparison used (timing attack prevention)
"""

import hashlib
import hmac
import time
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from src.api.routes.webhook_decisions import (
    parse_signature_header,
    verify_webhook_signature,
)


# ============================================================================
# Test Fixtures
# ============================================================================


@pytest.fixture
def webhook_secret():
    """Sample webhook secret for testing."""
    return "whsec_test_secret_1234567890abcdef"


@pytest.fixture
def sample_payload():
    """Sample JSON payload for signature testing."""
    return '{"request_id":"req_123","decision":"approved"}'


def compute_test_signature(secret: str, timestamp: int | None, payload: str) -> str:
    """Helper to compute valid signature for tests."""
    if timestamp is not None:
        signed_payload = f"{timestamp}.{payload}"
    else:
        signed_payload = payload

    return hmac.new(
        secret.encode("utf-8"),
        signed_payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


# ============================================================================
# Tests: parse_signature_header
# ============================================================================


class TestParseSignatureHeader:
    """Tests for parse_signature_header function."""

    def test_parse_with_timestamp(self):
        """Test parsing header with timestamp and signature."""
        header = "t=1234567890,v1=abc123def456"
        timestamp, signature = parse_signature_header(header)

        assert timestamp == 1234567890
        assert signature == "abc123def456"

    def test_parse_without_timestamp(self):
        """Test parsing header with signature only (no timestamp)."""
        header = "v1=abc123def456"
        timestamp, signature = parse_signature_header(header)

        assert timestamp is None
        assert signature == "abc123def456"

    def test_parse_multiple_parts(self):
        """Test parsing header with multiple parts in different order."""
        header = "v1=signature_value,t=9876543210,other=ignored"
        timestamp, signature = parse_signature_header(header)

        assert timestamp == 9876543210
        assert signature == "signature_value"

    def test_parse_missing_signature_raises(self):
        """Test that missing v1 signature raises ValueError."""
        header = "t=1234567890"
        with pytest.raises(ValueError, match="Missing v1 signature"):
            parse_signature_header(header)

    def test_parse_empty_header_raises(self):
        """Test that empty header raises ValueError."""
        header = ""
        with pytest.raises(ValueError, match="Missing v1 signature"):
            parse_signature_header(header)

    def test_parse_malformed_parts_ignored(self):
        """Test that malformed parts (no =) are ignored."""
        header = "malformed,v1=valid_signature,also_bad"
        timestamp, signature = parse_signature_header(header)

        assert timestamp is None
        assert signature == "valid_signature"

    def test_parse_timestamp_zero(self):
        """Test parsing timestamp value of zero."""
        header = "t=0,v1=signature"
        timestamp, signature = parse_signature_header(header)

        assert timestamp == 0
        assert signature == "signature"


# ============================================================================
# Tests: verify_webhook_signature - Valid Signatures
# ============================================================================


class TestVerifySignatureValid:
    """Tests for valid signature verification."""

    def test_valid_signature_with_timestamp(self, webhook_secret, sample_payload):
        """Test valid signature with timestamp is accepted."""
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=sample_payload,
            expected_signature=signature,
            require_timestamp=False,
        )

        assert result is True

    def test_valid_signature_without_timestamp(self, webhook_secret, sample_payload):
        """Test valid signature without timestamp is accepted when not required."""
        signature = compute_test_signature(webhook_secret, None, sample_payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=None,
            payload=sample_payload,
            expected_signature=signature,
            require_timestamp=False,
        )

        assert result is True

    def test_valid_signature_with_required_timestamp(self, webhook_secret, sample_payload):
        """Test valid signature with required timestamp is accepted."""
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=sample_payload,
            expected_signature=signature,
            require_timestamp=True,
        )

        assert result is True

    def test_valid_signature_at_tolerance_boundary(self, webhook_secret, sample_payload):
        """Test signature with timestamp at tolerance boundary."""
        # Timestamp 299 seconds ago (within 300s tolerance)
        timestamp = int(time.time()) - 299
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=sample_payload,
            expected_signature=signature,
            tolerance_seconds=300,
        )

        assert result is True


# ============================================================================
# Tests: verify_webhook_signature - Invalid Signatures
# ============================================================================


class TestVerifySignatureInvalid:
    """Tests for invalid signature rejection."""

    def test_invalid_signature_rejected(self, webhook_secret, sample_payload):
        """Test invalid signature is rejected with 401."""
        timestamp = int(time.time())

        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature="invalid_signature_value",
                require_timestamp=False,
            )

        assert exc_info.value.status_code == 401
        assert "Invalid webhook signature" in str(exc_info.value.detail)

    def test_wrong_secret_rejected(self, sample_payload):
        """Test signature computed with wrong secret is rejected."""
        correct_secret = "correct_secret"
        wrong_secret = "wrong_secret"
        timestamp = int(time.time())

        # Compute signature with wrong secret
        signature = compute_test_signature(wrong_secret, timestamp, sample_payload)

        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=correct_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=signature,
            )

        assert exc_info.value.status_code == 401

    def test_modified_payload_rejected(self, webhook_secret):
        """Test signature for modified payload is rejected."""
        original_payload = '{"decision":"approved"}'
        modified_payload = '{"decision":"rejected"}'
        timestamp = int(time.time())

        # Compute signature for original payload
        signature = compute_test_signature(webhook_secret, timestamp, original_payload)

        # Verify with modified payload
        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=modified_payload,
                expected_signature=signature,
            )

        assert exc_info.value.status_code == 401


# ============================================================================
# Tests: verify_webhook_signature - Timestamp Validation
# ============================================================================


class TestVerifySignatureTimestamp:
    """Tests for timestamp validation."""

    def test_expired_timestamp_rejected(self, webhook_secret, sample_payload):
        """Test timestamp older than tolerance is rejected."""
        # Timestamp 600 seconds ago (outside 300s tolerance)
        timestamp = int(time.time()) - 600
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=signature,
                tolerance_seconds=300,
            )

        assert exc_info.value.status_code == 401
        assert "Timestamp too old" in str(exc_info.value.detail)

    def test_future_timestamp_rejected(self, webhook_secret, sample_payload):
        """Test timestamp too far in future is rejected."""
        # Timestamp 600 seconds in future (outside 300s tolerance)
        timestamp = int(time.time()) + 600
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=signature,
                tolerance_seconds=300,
            )

        assert exc_info.value.status_code == 401
        assert "too far in future" in str(exc_info.value.detail)

    def test_missing_timestamp_when_required_rejected(self, webhook_secret, sample_payload):
        """Test missing timestamp when required is rejected."""
        signature = compute_test_signature(webhook_secret, None, sample_payload)

        with pytest.raises(HTTPException) as exc_info:
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=None,
                payload=sample_payload,
                expected_signature=signature,
                require_timestamp=True,
            )

        assert exc_info.value.status_code == 401
        assert "Timestamp required" in str(exc_info.value.detail)

    def test_custom_tolerance(self, webhook_secret, sample_payload):
        """Test custom tolerance value is respected."""
        # Timestamp 90 seconds ago
        timestamp = int(time.time()) - 90
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        # Should fail with 60s tolerance
        with pytest.raises(HTTPException):
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=signature,
                tolerance_seconds=60,
            )

        # Should pass with 120s tolerance
        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=sample_payload,
            expected_signature=signature,
            tolerance_seconds=120,
        )
        assert result is True


# ============================================================================
# Tests: Constant-Time Comparison (Timing Attack Prevention)
# ============================================================================


class TestConstantTimeComparison:
    """Tests to verify constant-time comparison is used."""

    def test_uses_hmac_compare_digest(self, webhook_secret, sample_payload):
        """Test that hmac.compare_digest is used for constant-time comparison."""
        timestamp = int(time.time())
        valid_signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        # Patch hmac.compare_digest to verify it's called
        with patch("src.api.routes.webhook_decisions.hmac.compare_digest") as mock_compare:
            mock_compare.return_value = True

            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=valid_signature,
            )

            # Verify compare_digest was called (not == operator)
            assert mock_compare.called
            call_args = mock_compare.call_args[0]
            assert len(call_args) == 2  # Two arguments: computed, expected


# ============================================================================
# Tests: Edge Cases
# ============================================================================


class TestEdgeCases:
    """Tests for edge cases and special scenarios."""

    def test_empty_payload(self, webhook_secret):
        """Test signature verification with empty payload."""
        payload = ""
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=payload,
            expected_signature=signature,
        )

        assert result is True

    def test_unicode_payload(self, webhook_secret):
        """Test signature verification with unicode characters in payload."""
        payload = '{"message":"Hello 世界 🎉"}'
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=payload,
            expected_signature=signature,
        )

        assert result is True

    def test_large_payload(self, webhook_secret):
        """Test signature verification with large payload."""
        # 100KB payload
        payload = '{"data":"' + "x" * 100000 + '"}'
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, payload)

        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=timestamp,
            payload=payload,
            expected_signature=signature,
        )

        assert result is True

    def test_special_characters_in_secret(self, sample_payload):
        """Test signature with special characters in secret."""
        special_secret = "whsec_!@#$%^&*()_+-=[]{}|;':\",./<>?"
        timestamp = int(time.time())
        signature = compute_test_signature(special_secret, timestamp, sample_payload)

        result = verify_webhook_signature(
            webhook_secret=special_secret,
            timestamp=timestamp,
            payload=sample_payload,
            expected_signature=signature,
        )

        assert result is True

    def test_signature_case_sensitivity(self, webhook_secret, sample_payload):
        """Test that signature comparison is case-sensitive."""
        timestamp = int(time.time())
        signature = compute_test_signature(webhook_secret, timestamp, sample_payload)

        # Uppercase signature should fail
        with pytest.raises(HTTPException):
            verify_webhook_signature(
                webhook_secret=webhook_secret,
                timestamp=timestamp,
                payload=sample_payload,
                expected_signature=signature.upper(),
            )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
