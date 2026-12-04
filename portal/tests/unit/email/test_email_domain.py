"""
Unit tests for EmailDomain model.

Email Connector
"""

import sys
from datetime import UTC, datetime

import pytest

# Add paths for imports
sys.path.insert(0, ".")
sys.path.insert(0, "portal/backend")

from portal.backend.src.models.email_domain import (
    DomainStatus,
    EmailDomain,
    create_email_domain,
)


class TestEmailDomainModel:
    """Tests for EmailDomain Pydantic model."""

    def test_create_email_domain_basic(self):
        """Test basic domain creation with factory function."""
        domain = create_email_domain(
            domain="example.com",
            company_id="comp_123",
        )

        assert domain.domain == "example.com"
        assert domain.company_id == "comp_123"
        assert domain.from_prefix == "notifications"  # default
        assert domain.status == DomainStatus.PENDING
        assert domain.is_default is False
        assert domain.created_at is not None

    def test_create_email_domain_with_prefix(self):
        """Test domain creation with custom prefix."""
        domain = create_email_domain(
            domain="acme.com",
            company_id="comp_456",
            from_prefix="approvals",
            created_by="user_789",
        )

        assert domain.from_prefix == "approvals"
        assert domain.created_by == "user_789"

    def test_get_from_address(self):
        """Test from address generation."""
        domain = create_email_domain(
            domain="company.io",
            company_id="comp_123",
            from_prefix="noreply",
        )

        assert domain.get_from_address() == "noreply@company.io"

    def test_domain_normalization(self):
        """Test domain is normalized to lowercase."""
        domain = create_email_domain(
            domain="EXAMPLE.COM",
            company_id="comp_123",
        )

        assert domain.domain == "example.com"

    def test_prefix_normalization(self):
        """Test prefix is normalized to lowercase."""
        domain = create_email_domain(
            domain="example.com",
            company_id="comp_123",
            from_prefix="APPROVALS",
        )

        assert domain.from_prefix == "approvals"

    def test_generate_dns_records(self):
        """Test DNS record generation."""
        domain = create_email_domain(
            domain="test.org",
            company_id="comp_123",
        )

        records = domain.generate_dns_records()

        assert records["spf_host"] == "test.org"
        assert "amazonses.com" in records["spf_value"]
        assert records["dkim_host"] == "lassare._domainkey.test.org"

    def test_mark_verified(self):
        """Test marking domain as verified."""
        domain = create_email_domain(
            domain="verified.com",
            company_id="comp_123",
        )

        assert domain.status == DomainStatus.PENDING

        domain.mark_verified("arn:aws:ses:us-east-1:123456:identity/verified.com")

        assert domain.status == DomainStatus.VERIFIED
        assert domain.verified_at is not None
        assert domain.ses_identity_arn == "arn:aws:ses:us-east-1:123456:identity/verified.com"
        assert domain.verification_error is None

    def test_mark_failed(self):
        """Test marking domain verification as failed."""
        domain = create_email_domain(
            domain="failed.com",
            company_id="comp_123",
        )

        domain.mark_failed("SPF record not found")

        assert domain.status == DomainStatus.FAILED
        assert domain.verification_error == "SPF record not found"
        assert domain.last_verification_attempt is not None


class TestDomainStatus:
    """Tests for DomainStatus enum."""

    def test_all_statuses_exist(self):
        """Test all expected statuses exist."""
        assert DomainStatus.PENDING.value == "pending"
        assert DomainStatus.VERIFYING.value == "verifying"
        assert DomainStatus.VERIFIED.value == "verified"
        assert DomainStatus.FAILED.value == "failed"

    def test_status_from_string(self):
        """Test creating status from string value."""
        domain = EmailDomain(
            domain="test.com",
            company_id="comp_123",
            status="verified",
            created_at=datetime.now(UTC).isoformat(),
        )

        assert domain.status == DomainStatus.VERIFIED


class TestEmailDomainValidation:
    """Tests for EmailDomain validation."""

    def test_domain_min_length(self):
        """Test domain minimum length validation."""
        with pytest.raises(ValueError):
            EmailDomain(
                domain="ab",  # Too short
                company_id="comp_123",
                created_at=datetime.now(UTC).isoformat(),
            )

    def test_prefix_min_length(self):
        """Test prefix minimum length validation."""
        with pytest.raises(ValueError):
            EmailDomain(
                domain="example.com",
                company_id="comp_123",
                from_prefix="",  # Too short
                created_at=datetime.now(UTC).isoformat(),
            )
