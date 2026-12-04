"""
Email Domain Model

Represents a custom email sending domain for a company.
Supports DNS verification for SPF/DKIM before enabling custom domain sending.

DynamoDB Schema:
- PK: COMPANY#{company_id}
- SK: EMAIL_DOMAIN#{domain}

Feature 005, Phase 16: Email Connector
Implements: Custom domain verification
"""

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DomainStatus(str, Enum):
    """Domain verification status."""

    PENDING = "pending"  # DNS records not yet added
    VERIFYING = "verifying"  # Verification in progress
    VERIFIED = "verified"  # DNS verified, ready for use
    FAILED = "failed"  # Verification failed (DNS not configured correctly)


class EmailDomain(BaseModel):
    """
    Email domain entity for custom email sending.

    Companies can add custom domains (e.g., acme.com) to send approval
    notifications from their own addresses (e.g., approvals@acme.com).

    Verification flow:
    1. Customer adds domain via POST /v1/settings/email/domains
    2. Portal generates SPF and DKIM records
    3. Customer configures DNS
    4. Customer triggers verification via GET /v1/settings/email/domains/{domain}/verify
    5. Portal verifies DNS and creates SES identity
    6. Domain status becomes 'verified'

    Example:
        domain = EmailDomain(
            domain="acme.com",
            company_id="comp_abc123",
            from_prefix="approvals",
            status=DomainStatus.PENDING,
        )
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    domain: str = Field(
        ...,
        min_length=3,
        max_length=253,
        description="Domain name (e.g., 'acme.com')",
    )
    company_id: str = Field(..., alias="companyId", description="Parent company ID")

    # Email configuration
    from_prefix: str = Field(
        default="notifications",
        alias="fromPrefix",
        min_length=1,
        max_length=64,
        description="Email prefix (e.g., 'notifications' for notifications@acme.com)",
    )
    is_default: bool = Field(
        default=False,
        alias="isDefault",
        description="Whether this is the default sending domain",
    )

    # Verification status
    status: DomainStatus = Field(
        default=DomainStatus.PENDING,
        description="Domain verification status",
    )
    verification_error: str | None = Field(
        default=None,
        alias="verificationError",
        description="Last verification error message",
    )
    verified_at: str | None = Field(
        default=None,
        alias="verifiedAt",
        description="ISO 8601 timestamp when domain was verified",
    )

    # DNS records (generated on creation)
    spf_record: str | None = Field(
        default=None,
        alias="spfRecord",
        description="Required SPF TXT record value",
    )
    dkim_selector: str = Field(
        default="lassare",
        alias="dkimSelector",
        description="DKIM selector name (e.g., 'lassare' for lassare._domainkey.acme.com)",
    )
    dkim_record: str | None = Field(
        default=None,
        alias="dkimRecord",
        description="Required DKIM TXT record value (populated after SES setup)",
    )

    # SES integration
    ses_identity_arn: str | None = Field(
        default=None,
        alias="sesIdentityArn",
        description="AWS SES domain identity ARN (set after verification)",
    )

    # Timestamps
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of creation")
    created_by: str | None = Field(
        default=None,
        alias="createdBy",
        description="User ID who added the domain",
    )
    updated_at: str | None = Field(
        default=None,
        alias="updatedAt",
        description="ISO 8601 timestamp of last update",
    )
    last_verification_attempt: str | None = Field(
        default=None,
        alias="lastVerificationAttempt",
        description="ISO 8601 timestamp of last verification attempt",
    )

    @field_validator("domain", mode="before")
    @classmethod
    def normalize_domain(cls, v: str) -> str:
        """Normalize domain to lowercase."""
        return v.lower().strip()

    @field_validator("from_prefix", mode="before")
    @classmethod
    def normalize_prefix(cls, v: str) -> str:
        """Normalize prefix to lowercase."""
        return v.lower().strip()

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v) -> DomainStatus:
        """Validate status is a valid DomainStatus."""
        if isinstance(v, str):
            return DomainStatus(v)
        return v

    def get_from_address(self) -> str:
        """Get the full from address for this domain."""
        return f"{self.from_prefix}@{self.domain}"

    def generate_dns_records(self) -> dict[str, str]:
        """
        Generate the required DNS records for this domain.

        Returns dict with:
        - spf_host: Host name for SPF record (usually just the domain)
        - spf_value: SPF TXT record value
        - dkim_host: Host name for DKIM record
        - dkim_value: DKIM TXT record value (placeholder until SES provides it)
        """
        return {
            "spf_host": self.domain,
            "spf_value": "v=spf1 include:amazonses.com ~all",
            "dkim_host": f"{self.dkim_selector}._domainkey.{self.domain}",
            "dkim_value": self.dkim_record or "(Will be provided after verification begins)",
        }

    def mark_verified(self, ses_identity_arn: str) -> None:
        """Mark domain as verified with SES identity."""
        self.status = DomainStatus.VERIFIED
        self.verified_at = datetime.now(UTC).isoformat()
        self.updated_at = datetime.now(UTC).isoformat()
        self.ses_identity_arn = ses_identity_arn
        self.verification_error = None

    def mark_failed(self, error: str) -> None:
        """Mark domain verification as failed."""
        self.status = DomainStatus.FAILED
        self.verification_error = error
        self.updated_at = datetime.now(UTC).isoformat()
        self.last_verification_attempt = datetime.now(UTC).isoformat()


def create_email_domain(
    domain: str,
    company_id: str,
    from_prefix: str = "notifications",
    created_by: str | None = None,
) -> EmailDomain:
    """
    Factory function to create a new EmailDomain.

    Args:
        domain: Domain name (e.g., 'acme.com')
        company_id: Company ID
        from_prefix: Email prefix (e.g., 'notifications')
        created_by: User ID who added the domain

    Returns:
        New EmailDomain instance with generated DNS records
    """
    now = datetime.now(UTC).isoformat()

    email_domain = EmailDomain(
        domain=domain,
        company_id=company_id,
        from_prefix=from_prefix,
        status=DomainStatus.PENDING,
        spf_record="v=spf1 include:amazonses.com ~all",
        dkim_selector="lassare",
        created_at=now,
        created_by=created_by,
    )

    return email_domain


# Example usage:
"""
from portal.backend.src.models.email_domain import (
    EmailDomain, DomainStatus, create_email_domain
)

# Create pending domain
domain = create_email_domain(
    domain="acme.com",
    company_id="comp_abc123",
    from_prefix="approvals",
    created_by="user_xyz",
)

# Get DNS records for customer
records = domain.generate_dns_records()
print(f"Add SPF record: {records['spf_host']} -> {records['spf_value']}")
print(f"Add DKIM record: {records['dkim_host']} -> {records['dkim_value']}")

# After verification
domain.mark_verified(ses_identity_arn="arn:aws:ses:us-east-1:123456789012:identity/acme.com")
"""
