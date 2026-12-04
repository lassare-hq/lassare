"""
Unit tests for PII Redaction

Tests PII detection, redaction accuracy, and false positive rates.
Target: >95% precision for all PII types.
"""

import pytest

from src.utils.pii_redaction import PIIRedactor, PIIType


class TestPIIDetection:
    """Test PII pattern detection accuracy."""

    def setup_method(self):
        """Initialize redactor before each test."""
        self.redactor = PIIRedactor()

    def test_email_detection(self):
        """Test email pattern detection."""
        # Valid emails
        assert PIIType.EMAIL in self.redactor.detect_pii_types("Contact: user@example.com")
        assert PIIType.EMAIL in self.redactor.detect_pii_types("john.doe+tag@company.co.uk")
        assert PIIType.EMAIL in self.redactor.detect_pii_types("Email me at admin@test.org")

        # Should NOT match
        assert PIIType.EMAIL not in self.redactor.detect_pii_types("@username on Twitter")
        assert PIIType.EMAIL not in self.redactor.detect_pii_types("Price: $100@item")

    def test_ssn_detection(self):
        """Test US SSN pattern detection."""
        # Valid SSNs
        assert PIIType.SSN in self.redactor.detect_pii_types("SSN: 123-45-6789")
        assert PIIType.SSN in self.redactor.detect_pii_types("ID: 987654321")

        # Should NOT match (too short, too long, wrong format)
        assert PIIType.SSN not in self.redactor.detect_pii_types("12345")
        assert PIIType.SSN not in self.redactor.detect_pii_types("12-34-5678")  # Wrong format
        assert PIIType.SSN not in self.redactor.detect_pii_types("Phone: 1234567890")  # 10 digits

    def test_credit_card_detection_with_luhn(self):
        """Test credit card detection with Luhn validation."""
        # Valid credit cards (pass Luhn check)
        assert PIIType.CREDIT_CARD in self.redactor.detect_pii_types("Card: 4111 1111 1111 1111")  # Visa test card
        assert PIIType.CREDIT_CARD in self.redactor.detect_pii_types("4111-1111-1111-1111")
        assert PIIType.CREDIT_CARD in self.redactor.detect_pii_types("5425233430109903")  # Mastercard

        # Invalid Luhn checksum (should NOT match)
        assert PIIType.CREDIT_CARD not in self.redactor.detect_pii_types("1234 5678 9012 3456")

    def test_phone_detection(self):
        """Test phone number pattern detection."""
        # Valid phone numbers
        assert PIIType.PHONE in self.redactor.detect_pii_types("Call: (555) 123-4567")
        assert PIIType.PHONE in self.redactor.detect_pii_types("+1-555-123-4567")
        assert PIIType.PHONE in self.redactor.detect_pii_types("Contact: 5551234567")

        # Should NOT match
        assert PIIType.PHONE not in self.redactor.detect_pii_types("12345")  # Too short

    def test_api_key_detection(self):
        """Test API key pattern detection."""
        # AWS Access Key
        assert PIIType.AWS_KEY in self.redactor.detect_pii_types("Key: AKIAIOSFODNN7EXAMPLE")

        # GitHub PAT (36 chars after ghp_)
        assert PIIType.GITHUB_KEY in self.redactor.detect_pii_types("Token: ghp_123456789012345678901234567890123456")

        # Stripe Secret Key (24 chars after sk_live_)
        assert PIIType.STRIPE_KEY in self.redactor.detect_pii_types("Secret: sk_live_123456789012345678901234")


class TestRedactionForLogs:
    """Test complete redaction for CloudWatch logs."""

    def setup_method(self):
        """Initialize redactor before each test."""
        self.redactor = PIIRedactor()

    def test_redact_email_in_string(self):
        """Test email redaction in plain string."""
        text = "Contact user@example.com for support"
        redacted = self.redactor.redact_for_logs(text)

        assert "user@example.com" not in redacted
        assert "[REDACTED:EMAIL]" in redacted
        assert "Contact" in redacted  # Non-PII preserved

    def test_redact_multiple_pii_types(self):
        """Test redaction of multiple PII types in one string."""
        text = "Email: user@example.com, Phone: 555-123-4567, SSN: 123-45-6789"
        redacted = self.redactor.redact_for_logs(text)

        assert "user@example.com" not in redacted
        assert "555-123-4567" not in redacted
        assert "123-45-6789" not in redacted
        assert "[REDACTED:EMAIL]" in redacted
        assert "[REDACTED:PHONE]" in redacted
        assert "[REDACTED:SSN]" in redacted

    def test_redact_dict_with_explicit_fields(self):
        """Test Priority 1: Explicit pii_fields marking."""
        payload = {
            "email": "user@example.com",
            "name": "John Doe",
            "description": "Contact user@example.com or call 555-1234567",
        }

        # Only redact 'email' field explicitly (Priority 1)
        redacted = self.redactor.redact_for_logs(payload, pii_fields=["email"])

        assert redacted["email"] == "[REDACTED:EMAIL]"
        assert redacted["name"] == "John Doe"  # Not in pii_fields
        # Description still has PII since not in pii_fields and no auto-detection when explicit
        assert "user@example.com" in redacted["description"]

    def test_redact_dict_with_auto_detection(self):
        """Test Priority 2: Automatic pattern detection."""
        payload = {
            "email": "user@example.com",
            "name": "John Doe",
            "notes": "Contact: admin@company.com",
        }

        # Auto-detect (Priority 2) - no pii_fields specified
        redacted = self.redactor.redact_for_logs(payload)

        assert "[REDACTED:EMAIL]" in redacted["email"]
        assert redacted["name"] == "John Doe"  # No PII
        assert "[REDACTED:EMAIL]" in redacted["notes"]
        assert "admin@company.com" not in redacted["notes"]

    def test_redact_nested_dict(self):
        """Test redaction in nested dictionaries."""
        payload = {
            "user": {
                "contact": {
                    "email": "user@example.com",
                    "phone": "555-123-4567",
                },
                "name": "John",
            },
            "ssn": "123-45-6789",
        }

        redacted = self.redactor.redact_for_logs(payload)

        assert "[REDACTED:EMAIL]" in redacted["user"]["contact"]["email"]
        assert "[REDACTED:PHONE]" in redacted["user"]["contact"]["phone"]
        assert redacted["user"]["name"] == "John"
        assert "[REDACTED:SSN]" in redacted["ssn"]

    def test_redact_list_of_dicts(self):
        """Test redaction in list of dictionaries."""
        payload = {
            "users": [
                {"email": "user1@example.com", "name": "Alice"},
                {"email": "user2@example.com", "name": "Bob"},
            ]
        }

        redacted = self.redactor.redact_for_logs(payload)

        assert "[REDACTED:EMAIL]" in redacted["users"][0]["email"]
        assert "[REDACTED:EMAIL]" in redacted["users"][1]["email"]
        assert redacted["users"][0]["name"] == "Alice"
        assert redacted["users"][1]["name"] == "Bob"

    def test_redact_api_keys(self):
        """Test API key redaction."""
        payload = {
            "aws_key": "AKIAIOSFODNN7EXAMPLE",
            "github_token": "ghp_123456789012345678901234567890123456",
            "stripe_secret": "sk_live_123456789012345678901234",
        }

        redacted = self.redactor.redact_for_logs(payload)

        assert "[REDACTED:AWS_KEY]" in redacted["aws_key"]
        assert "[REDACTED:GITHUB_KEY]" in redacted["github_token"]
        assert "[REDACTED:STRIPE_KEY]" in redacted["stripe_secret"]

    def test_max_recursion_depth(self):
        """Test that max recursion depth is respected."""
        # Create deeply nested structure
        payload = {"level1": {"level2": {"level3": {"level4": {"level5": {"level6": "deep"}}}}}}

        # Should not crash - max depth is 5
        redacted = self.redactor.redact_for_logs(payload)
        assert redacted is not None


class TestRedactionForAudit:
    """Test partial redaction for audit trail."""

    def setup_method(self):
        """Initialize redactor before each test."""
        self.redactor = PIIRedactor()

    def test_partial_mask_ssn(self):
        """Test SSN partial masking (preserves last 4)."""
        text = "SSN: 123-45-6789"
        redacted = self.redactor.redact_for_audit(text, pii_fields=None)

        assert "123-45-6789" not in redacted
        # Last 4 digits preserved
        assert "6789" in redacted or "****6789" in redacted

    def test_partial_mask_credit_card(self):
        """Test credit card partial masking."""
        text = "Card: 4111 1111 1111 1111"
        redacted = self.redactor.redact_for_audit(text)

        assert "4111 1111 1111 1111" not in redacted
        # Last 4 preserved
        assert "1111" in redacted

    def test_partial_mask_email(self):
        """Test email partial masking."""
        payload = {"email": "user@example.com"}
        redacted = self.redactor.redact_for_audit(payload)

        # Last 4 chars preserved
        assert ".com" in redacted["email"]
        assert "user@example" not in redacted["email"]

    def test_explicit_field_partial_mask(self):
        """Test explicit field partial masking."""
        payload = {"secret_key": "sk_live_123456789012345678901234"}

        redacted = self.redactor.redact_for_audit(payload, pii_fields=["secret_key"])

        # Last 4 preserved for audit
        assert "1234" in redacted["secret_key"] or "****" in redacted["secret_key"]
        assert "sk_live_123456789012345678901234" not in redacted["secret_key"]


class TestFalsePositives:
    """Test false positive rate (target >95% precision)."""

    def setup_method(self):
        """Initialize redactor before each test."""
        self.redactor = PIIRedactor()

    def test_no_false_positive_for_urls(self):
        """URLs should not be flagged as emails."""
        text = "Visit https://example.com/path"
        types = self.redactor.detect_pii_types(text)

        # Should NOT detect email in URL
        assert PIIType.EMAIL not in types

    def test_no_false_positive_for_random_numbers(self):
        """Random numbers should not be flagged as SSN."""
        text = "Order ID: 123456789012345"  # 15 digits
        types = self.redactor.detect_pii_types(text)

        # Should NOT detect SSN (needs exactly 9 digits)
        assert PIIType.SSN not in types

    def test_no_false_positive_for_dates(self):
        """Dates should not be flagged as SSN."""
        text = "Date: 12-31-2025"
        types = self.redactor.detect_pii_types(text)

        # Should NOT detect SSN (wrong format)
        assert PIIType.SSN not in types

    def test_credit_card_luhn_validation(self):
        """Invalid credit card checksums should be rejected."""
        # Invalid Luhn checksum
        text = "Card: 1234 5678 9012 3456"
        types = self.redactor.detect_pii_types(text)

        # Should NOT detect as credit card (fails Luhn)
        assert PIIType.CREDIT_CARD not in types

    def test_no_false_positive_for_version_numbers(self):
        """Version numbers should not be flagged."""
        text = "Version 1.2.3.4567"
        types = self.redactor.detect_pii_types(text)

        # Should NOT detect phone number
        assert PIIType.PHONE not in types


class TestEdgeCases:
    """Test edge cases and error handling."""

    def setup_method(self):
        """Initialize redactor before each test."""
        self.redactor = PIIRedactor()

    def test_empty_string(self):
        """Test redaction of empty string."""
        assert self.redactor.redact_for_logs("") == ""

    def test_empty_dict(self):
        """Test redaction of empty dict."""
        assert self.redactor.redact_for_logs({}) == {}

    def test_empty_list(self):
        """Test redaction of empty list."""
        assert self.redactor.redact_for_logs([]) == []

    def test_none_value(self):
        """Test redaction of None."""
        payload = {"value": None}
        redacted = self.redactor.redact_for_logs(payload)
        assert redacted["value"] is None

    def test_integer_value(self):
        """Test that integers are preserved."""
        payload = {"count": 42}
        redacted = self.redactor.redact_for_logs(payload)
        assert redacted["count"] == 42

    def test_boolean_value(self):
        """Test that booleans are preserved."""
        payload = {"active": True}
        redacted = self.redactor.redact_for_logs(payload)
        assert redacted["active"] is True

    def test_mixed_types(self):
        """Test redaction with mixed data types."""
        payload = {
            "string": "user@example.com",
            "int": 123,
            "bool": True,
            "none": None,
            "list": [1, 2, "admin@test.com"],
        }

        redacted = self.redactor.redact_for_logs(payload)

        assert "[REDACTED:EMAIL]" in redacted["string"]
        assert redacted["int"] == 123
        assert redacted["bool"] is True
        assert redacted["none"] is None
        assert "[REDACTED:EMAIL]" in redacted["list"][2]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
