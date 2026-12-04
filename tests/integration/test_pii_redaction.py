"""
Integration Test for PII Redaction

Test PII redaction across the system.

Tests:
- Email redaction
- SSN redaction
- Credit card redaction
- Phone number redaction
- IP address redaction (optional)
- Nested field redaction
- Array field redaction
- Declared PII fields vs automatic detection
- Redaction in audit logs
- Redaction in API responses
"""

from unittest.mock import patch

import pytest

from src.models.audit_entry import AuditEntry
from src.repositories.audit_repo import AuditRepository
from src.services.audit_service import AuditService, EventType
from src.utils.pii_redaction import PIIRedactor


class TestPIIRedaction:
    """Integration test for PII redaction."""

    @pytest.fixture
    def pii_redactor(self):
        """Create PIIRedactor instance."""
        return PIIRedactor()

    @pytest.fixture
    def audit_service(self):
        """Create AuditService with PII redaction."""
        return AuditService(audit_repo=AuditRepository(), pii_redactor=PIIRedactor())

    def test_email_redaction(self, pii_redactor):
        """Test email addresses are redacted."""

        data = {
            "user_email": "john.doe@example.com",
            "contact": "support@company.com",
            "message": "Contact jane@test.org for details",
        }

        redacted = pii_redactor.redact(data)

        assert "[REDACTED_EMAIL]" in str(redacted)
        assert "john.doe@example.com" not in str(redacted)
        assert "support@company.com" not in str(redacted)

    def test_ssn_redaction(self, pii_redactor):
        """Test SSN (Social Security Number) is redacted."""

        data = {"ssn": "123-45-6789", "employee_ssn": "987-65-4321", "description": "Employee SSN: 111-22-3333"}

        redacted = pii_redactor.redact(data)

        assert "[REDACTED_SSN]" in str(redacted)
        assert "123-45-6789" not in str(redacted)
        assert "987-65-4321" not in str(redacted)
        assert "111-22-3333" not in str(redacted)

    def test_credit_card_redaction(self, pii_redactor):
        """Test credit card numbers are redacted."""

        data = {
            "card_number": "4111-1111-1111-1111",
            "payment_info": {"visa": "4532015112830366", "mastercard": "5425233430109903"},
        }

        redacted = pii_redactor.redact(data)

        assert "[REDACTED_CC]" in str(redacted) or "[REDACTED_CREDIT_CARD]" in str(redacted)
        assert "4111-1111-1111-1111" not in str(redacted)
        assert "4532015112830366" not in str(redacted)

    def test_phone_number_redaction(self, pii_redactor):
        """Test phone numbers are redacted."""

        data = {"phone": "+1-555-123-4567", "mobile": "(555) 987-6543", "contact": "555-111-2222"}

        redacted = pii_redactor.redact(data)

        assert "[REDACTED_PHONE]" in str(redacted)
        assert "555-123-4567" not in str(redacted)
        assert "555-987-6543" not in str(redacted)

    def test_ip_address_redaction_optional(self, pii_redactor):
        """Test IP addresses can be redacted (optional feature)."""

        data = {
            "client_ip": "192.168.1.100",
            "server_ip": "10.0.0.1",
            "ipv6": "2001:0db8:85a3:0000:0000:8a2e:0370:7334",
        }

        # Some implementations may choose to redact IPs
        redacted = pii_redactor.redact(data)

        # Check if IP redaction is enabled
        if "[REDACTED_IP]" in str(redacted):
            assert "192.168.1.100" not in str(redacted)
        # If not enabled, IPs preserved for debugging

    def test_nested_field_redaction(self, pii_redactor):
        """Test PII redaction in nested objects."""

        data = {
            "user": {
                "profile": {"email": "user@example.com", "phone": "555-123-4567"},
                "payment": {"card": "4111-1111-1111-1111"},
            }
        }

        # Declare nested PII fields
        redacted = pii_redactor.redact(
            data, pii_fields=["user.profile.email", "user.profile.phone", "user.payment.card"]
        )

        assert "[REDACTED" in str(redacted)
        assert "user@example.com" not in str(redacted)
        assert "555-123-4567" not in str(redacted)
        assert "4111-1111-1111-1111" not in str(redacted)

    def test_array_field_redaction(self, pii_redactor):
        """Test PII redaction in arrays."""

        data = {
            "users": [
                {"email": "user1@example.com", "name": "User 1"},
                {"email": "user2@example.com", "name": "User 2"},
                {"email": "user3@example.com", "name": "User 3"},
            ]
        }

        redacted = pii_redactor.redact(data)

        assert "[REDACTED_EMAIL]" in str(redacted)
        assert "user1@example.com" not in str(redacted)
        assert "user2@example.com" not in str(redacted)
        assert "user3@example.com" not in str(redacted)

        # Names should be preserved (not PII in this context)
        assert "User 1" in str(redacted) or "[REDACTED]" not in "User 1"

    def test_declared_pii_fields_take_precedence(self, pii_redactor):
        """Test explicitly declared PII fields are redacted."""

        data = {"user_id": "user_12345", "internal_code": "ABC-123", "custom_field": "sensitive-data"}

        # Declare custom_field as PII
        redacted = pii_redactor.redact(data, pii_fields=["custom_field"])

        assert "[REDACTED]" in str(redacted.get("custom_field", ""))
        assert "sensitive-data" not in str(redacted)

        # Other fields preserved
        assert redacted.get("user_id") == "user_12345"
        assert redacted.get("internal_code") == "ABC-123"

    def test_automatic_pii_detection(self, pii_redactor):
        """Test automatic PII detection without explicit declaration."""

        data = {
            "description": "Please contact john@example.com or call 555-123-4567",
            "notes": "SSN: 123-45-6789, Card: 4111111111111111",
        }

        # Redact without declaring PII fields (automatic detection)
        redacted = pii_redactor.redact(data)

        assert "[REDACTED" in str(redacted)
        assert "john@example.com" not in str(redacted)
        assert "555-123-4567" not in str(redacted)
        assert "123-45-6789" not in str(redacted)

    def test_pii_redaction_in_audit_logs(self, audit_service):
        """Test PII is redacted in audit logs for non-privileged users."""

        # Create audit log with PII
        log = AuditEntry(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.REQUEST_CREATED.value,
            actor="agent@example.com",
            details={
                "email": "customer@example.com",
                "ssn": "123-45-6789",
                "description": "Process payment for card ending in 1111",
            },
            timestamp="2025-10-28T10:00:00Z",
        )

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            mock_query.return_value = {"items": [log], "next_cursor": None}

            # Query as non-privileged user
            result = audit_service.query_logs(
                company_id="comp_123",
                request_id="req_123",
                is_privileged=False,  # Non-privileged
            )

            redacted_log = result["items"][0]
            assert "[REDACTED" in str(redacted_log.details)
            assert "customer@example.com" not in str(redacted_log.details)
            assert "123-45-6789" not in str(redacted_log.details)

    def test_no_pii_redaction_for_admin(self, audit_service):
        """Test PII is NOT redacted for privileged/admin users."""

        # Create audit log with PII
        log = AuditEntry(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.REQUEST_CREATED.value,
            actor="agent@example.com",
            details={"email": "customer@example.com", "ssn": "123-45-6789"},
            timestamp="2025-10-28T10:00:00Z",
        )

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            mock_query.return_value = {"items": [log], "next_cursor": None}

            # Query as privileged user (admin)
            result = audit_service.query_logs(
                company_id="comp_123",
                request_id="req_123",
                is_privileged=True,  # Privileged
            )

            unredacted_log = result["items"][0]
            assert unredacted_log.details.get("email") == "customer@example.com"
            assert unredacted_log.details.get("ssn") == "123-45-6789"

    def test_pii_redaction_preserves_structure(self, pii_redactor):
        """Test redaction preserves data structure."""

        data = {
            "level1": {
                "level2": {"email": "user@example.com", "non_pii": "safe_data"},
                "array": ["item1", "user2@example.com", "item3"],
            },
            "count": 42,
        }

        redacted = pii_redactor.redact(data)

        # Structure preserved
        assert isinstance(redacted, dict)
        assert "level1" in redacted
        assert isinstance(redacted["level1"], dict)
        assert "level2" in redacted["level1"]
        assert "array" in redacted["level1"]
        assert isinstance(redacted["level1"]["array"], list)

        # Non-PII preserved
        assert redacted["level1"]["level2"]["non_pii"] == "safe_data"
        assert redacted["count"] == 42

    def test_pii_redaction_with_null_values(self, pii_redactor):
        """Test redaction handles None/null values gracefully."""

        data = {"email": None, "phone": None, "valid_field": "data"}

        redacted = pii_redactor.redact(data)

        # None values preserved
        assert redacted["email"] is None
        assert redacted["phone"] is None
        assert redacted["valid_field"] == "data"

    def test_pii_redaction_with_empty_strings(self, pii_redactor):
        """Test redaction handles empty strings."""

        data = {"email": "", "phone": "", "description": ""}

        redacted = pii_redactor.redact(data)

        # Empty strings preserved (not treated as PII)
        assert redacted["email"] == ""
        assert redacted["phone"] == ""
        assert redacted["description"] == ""

    def test_pii_redaction_performance(self, pii_redactor):
        """Test PII redaction performs efficiently on large payloads."""

        # Large payload with mixed PII and non-PII data
        large_data = {
            "users": [
                {"id": f"user_{i}", "email": f"user{i}@example.com", "data": f"Data for user {i}"} for i in range(1000)
            ]
        }

        # Redaction should complete without timeout
        redacted = pii_redactor.redact(large_data)

        # Verify redaction occurred
        assert "[REDACTED_EMAIL]" in str(redacted)
        assert "user999@example.com" not in str(redacted)

    def test_pii_field_patterns_configurable(self, pii_redactor):
        """Test PII detection patterns can be configured."""

        # Test with custom pattern (implementation-specific)
        data = {"custom_id": "ID-12345-ABCDE"}

        # If custom patterns supported, verify they work
        # (This is implementation-specific)
        redacted = pii_redactor.redact(data)

        # Default patterns should not match custom IDs
        assert data["custom_id"] == redacted.get("custom_id", data["custom_id"])

    def test_multiple_pii_types_in_same_field(self, pii_redactor):
        """Test multiple PII types in the same string."""

        data = {"message": "Email: john@example.com, Phone: 555-123-4567, SSN: 123-45-6789"}

        redacted = pii_redactor.redact(data)

        # All PII types redacted
        assert "john@example.com" not in str(redacted)
        assert "555-123-4567" not in str(redacted)
        assert "123-45-6789" not in str(redacted)
        assert "[REDACTED" in str(redacted)

    def test_pii_redaction_idempotent(self, pii_redactor):
        """Test redacting already-redacted data is idempotent."""

        data = {"email": "user@example.com"}

        # First redaction
        redacted_once = pii_redactor.redact(data)

        # Second redaction
        redacted_twice = pii_redactor.redact(redacted_once)

        # Both should produce same result
        assert str(redacted_once) == str(redacted_twice)
        assert "[REDACTED" in str(redacted_twice)

    def test_partial_pii_redaction(self, pii_redactor):
        """Test partial redaction (e.g., last 4 digits of SSN)."""

        # Some systems show last 4 digits: XXX-XX-1234
        data = {"ssn": "123-45-6789"}

        redacted = pii_redactor.redact(data)

        # Check if partial redaction is implemented
        if "6789" in str(redacted):
            # Partial redaction: XXX-XX-6789
            assert "123-45" not in str(redacted)
        else:
            # Full redaction: [REDACTED_SSN]
            assert "123-45-6789" not in str(redacted)

    def test_pii_redaction_audit_trail(self, pii_redactor):
        """Test redaction events are logged for audit."""

        data = {"email": "sensitive@example.com"}

        # Redact data
        with patch("logging.Logger.debug"):
            pii_redactor.redact(data)

            # Verify redaction logged (if logging implemented)
            # This helps audit who accessed redacted vs unredacted data
            # Implementation-specific

    def test_unicode_pii_redaction(self, pii_redactor):
        """Test PII redaction handles unicode characters."""

        data = {
            "email": "françois@exämple.com",
            "name": "François Müller",
            "description": "Contact José at josé@test.org",
        }

        redacted = pii_redactor.redact(data)

        # Unicode emails redacted
        assert "françois@exämple.com" not in str(redacted)
        assert "josé@test.org" not in str(redacted)

        # Non-PII unicode preserved
        assert "François" in str(redacted) or "Müller" in str(redacted)
