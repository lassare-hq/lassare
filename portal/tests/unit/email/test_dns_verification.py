"""
Unit tests for DNS verification service.

Email Connector
"""

import sys
from unittest.mock import MagicMock, patch

import pytest

# Add paths for imports
sys.path.insert(0, ".")
sys.path.insert(0, "portal/backend")

from portal.backend.src.services.dns_verification_service import (
    DKIM_SELECTOR,
    EXPECTED_SPF_INCLUDE,
    DNSVerificationResult,
    DNSVerificationService,
    get_dns_verification_service,
)


class TestDNSVerificationResult:
    """Tests for DNSVerificationResult dataclass."""

    def test_success_result(self):
        """Test successful verification result."""
        result = DNSVerificationResult(
            success=True,
            spf_valid=True,
            dkim_valid=True,
            spf_record_found="v=spf1 include:amazonses.com ~all",
            dkim_record_found="v=DKIM1; p=abc123",
        )

        assert result.success is True
        assert result.error_message is None

    def test_failed_result(self):
        """Test failed verification result."""
        result = DNSVerificationResult(
            success=False,
            spf_valid=False,
            dkim_valid=True,
            spf_error="No SPF record found",
        )

        assert result.success is False
        assert "SPF" in result.error_message

    def test_combined_error_message(self):
        """Test combined error message when both fail."""
        result = DNSVerificationResult(
            success=False,
            spf_valid=False,
            dkim_valid=False,
            spf_error="SPF missing",
            dkim_error="DKIM missing",
        )

        error = result.error_message
        assert "SPF" in error
        assert "DKIM" in error


class TestDNSVerificationService:
    """Tests for DNSVerificationService."""

    def test_service_initialization(self):
        """Test service initializes with correct defaults."""
        service = DNSVerificationService()

        assert service.timeout == 5.0
        assert service.resolver is not None

    def test_service_custom_timeout(self):
        """Test service with custom timeout."""
        service = DNSVerificationService(timeout=10.0)

        assert service.timeout == 10.0

    def test_get_dns_instructions(self):
        """Test DNS instructions generation."""
        service = DNSVerificationService()
        instructions = service.get_dns_instructions("example.com")

        assert "spf" in instructions
        assert "dkim" in instructions
        assert instructions["spf"]["type"] == "TXT"
        assert instructions["spf"]["host"] == "example.com"
        assert "amazonses.com" in instructions["spf"]["value"]
        assert instructions["dkim"]["host"] == f"{DKIM_SELECTOR}._domainkey.example.com"

    @patch("portal.backend.src.services.dns_verification_service.dns.resolver.Resolver")
    def test_verify_spf_success(self, mock_resolver_class):
        """Test successful SPF verification."""
        # Setup mock
        mock_resolver = MagicMock()
        mock_resolver_class.return_value = mock_resolver

        mock_rdata = MagicMock()
        mock_rdata.to_text.return_value = '"v=spf1 include:amazonses.com ~all"'
        mock_resolver.resolve.return_value = [mock_rdata]

        service = DNSVerificationService()
        service.resolver = mock_resolver

        is_valid, error, record = service._verify_spf("example.com")

        assert is_valid is True
        assert error is None
        assert EXPECTED_SPF_INCLUDE in record

    @patch("portal.backend.src.services.dns_verification_service.dns.resolver.Resolver")
    def test_verify_spf_missing_include(self, mock_resolver_class):
        """Test SPF verification fails when include is missing."""
        mock_resolver = MagicMock()
        mock_resolver_class.return_value = mock_resolver

        mock_rdata = MagicMock()
        mock_rdata.to_text.return_value = '"v=spf1 include:otherprovider.com ~all"'
        mock_resolver.resolve.return_value = [mock_rdata]

        service = DNSVerificationService()
        service.resolver = mock_resolver

        is_valid, error, record = service._verify_spf("example.com")

        assert is_valid is False
        assert "missing" in error.lower()

    @patch("portal.backend.src.services.dns_verification_service.dns.resolver.Resolver")
    def test_verify_dkim_success(self, mock_resolver_class):
        """Test successful DKIM verification."""
        mock_resolver = MagicMock()
        mock_resolver_class.return_value = mock_resolver

        mock_rdata = MagicMock()
        mock_rdata.to_text.return_value = '"v=DKIM1; p=MIGfMA0GCSqGSIb3DQEBAQUAA4..."'
        mock_resolver.resolve.return_value = [mock_rdata]

        service = DNSVerificationService()
        service.resolver = mock_resolver

        is_valid, error, record = service._verify_dkim("example.com")

        assert is_valid is True
        assert error is None


class TestGetDNSVerificationService:
    """Tests for singleton service getter."""

    def test_singleton_returns_same_instance(self):
        """Test that get_dns_verification_service returns singleton."""
        # Reset singleton
        import portal.backend.src.services.dns_verification_service as dns_module

        dns_module._dns_service = None

        service1 = get_dns_verification_service()
        service2 = get_dns_verification_service()

        assert service1 is service2


class TestConstants:
    """Tests for module constants."""

    def test_expected_spf_include(self):
        """Test expected SPF include constant."""
        assert EXPECTED_SPF_INCLUDE == "include:amazonses.com"

    def test_dkim_selector(self):
        """Test DKIM selector constant."""
        assert DKIM_SELECTOR == "lassare"
