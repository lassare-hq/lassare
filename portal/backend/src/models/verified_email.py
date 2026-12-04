"""
Verified Email Domain Model

Represents a company-level verified email address.
Email verification is company-scoped - verify once, use in any approver.

DynamoDB Schema:
- PK: COMPANY#{company_id}
- SK: VERIFIED_EMAIL#{email_hash}

Implements: VerifiedEmail model
Addresses: Promotion wizard consistency and security hardening
"""

import hashlib
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class VerificationMethod(str, Enum):
    """How the email was verified."""

    LINK_CLICK = "link_click"  # User clicked verification link in email
    ADMIN_OVERRIDE = "admin_override"  # Admin manually verified (rare)


class VerifiedEmail(BaseModel):
    """
    Verified email entity for company-level email verification.

    Once an email is verified for a company, it can be used in any approver
    without requiring re-verification. This eliminates redundant verification
    and improves the promotion wizard flow.

    Key features:
    - Company-scoped verification (verify once, use anywhere)
    - Email hash for SK to avoid special characters
    - Usage tracking for analytics
    - Verification method tracking for audit

    Example:
        verified_email = VerifiedEmail(
            email="john@example.com",
            company_id="comp_abc123",
            verified_by="admin@example.com",
            verification_method=VerificationMethod.LINK_CLICK
        )
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    email: str = Field(
        ...,
        min_length=3,
        max_length=254,
        description="Email address (stored in original form)",
    )
    email_hash: str = Field(
        default="",
        alias="emailHash",
        description="SHA256 hash of lowercase email (used in SK)",
    )
    company_id: str = Field(..., alias="companyId", description="Parent company ID")

    # Verification tracking
    verified_at: str = Field(
        ...,
        alias="verifiedAt",
        description="ISO 8601 timestamp when email was verified",
    )
    verified_by: str = Field(
        ...,
        alias="verifiedBy",
        description="User who initiated verification (admin email)",
    )
    verification_method: VerificationMethod = Field(
        default=VerificationMethod.LINK_CLICK,
        alias="verificationMethod",
        description="How the email was verified",
    )

    # Optional metadata
    first_approver_id: str | None = Field(
        default=None,
        alias="firstApproverId",
        description="First approver that used this email",
    )
    usage_count: int = Field(
        default=1,
        alias="usageCount",
        ge=0,
        description="Number of approvers using this email",
    )
    last_used_at: str | None = Field(
        default=None,
        alias="lastUsedAt",
        description="ISO 8601 timestamp of last assignment to an approver",
    )

    # Timestamps
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="ISO 8601 timestamp of creation",
    )
    updated_at: str | None = Field(
        default=None,
        alias="updatedAt",
        description="ISO 8601 timestamp of last update",
    )

    def __init__(self, **data: Any) -> None:
        """Initialize and compute email_hash if not provided."""
        super().__init__(**data)
        if not self.email_hash:
            self.email_hash = self.compute_email_hash(self.email)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        """Basic email format validation and normalization."""
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email format")
        return v.lower().strip()

    @field_validator("verification_method", mode="before")
    @classmethod
    def validate_verification_method(cls, v: Any) -> VerificationMethod:
        """Validate verification_method is a valid VerificationMethod."""
        if isinstance(v, str):
            return VerificationMethod(v)
        return v

    @staticmethod
    def compute_email_hash(email: str) -> str:
        """
        Compute SHA256 hash of lowercase email for use in SK.

        This avoids special characters in the sort key while still
        allowing efficient lookup.

        Args:
            email: Email address

        Returns:
            SHA256 hex digest of lowercase email
        """
        normalized = email.lower().strip()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def increment_usage(self) -> None:
        """Increment usage count and update last_used_at timestamp."""
        self.usage_count += 1
        self.last_used_at = datetime.now(UTC).isoformat()
        self.updated_at = datetime.now(UTC).isoformat()


def create_verified_email(
    email: str,
    company_id: str,
    verified_by: str,
    verification_method: VerificationMethod = VerificationMethod.LINK_CLICK,
    first_approver_id: str | None = None,
) -> VerifiedEmail:
    """
    Factory function to create a new VerifiedEmail.

    Args:
        email: Email address to verify
        company_id: Company ID
        verified_by: Email of user who initiated verification
        verification_method: How the email was verified
        first_approver_id: Optional ID of first approver using this email

    Returns:
        New VerifiedEmail instance
    """
    now = datetime.now(UTC).isoformat()

    return VerifiedEmail(
        email=email,
        company_id=company_id,
        verified_at=now,
        verified_by=verified_by,
        verification_method=verification_method,
        first_approver_id=first_approver_id,
        usage_count=1,
        last_used_at=now,
        created_at=now,
    )


# Example usage:
"""
from portal.backend.src.models.verified_email import (
    VerifiedEmail, VerificationMethod, create_verified_email
)

# Create verified email record
verified_email = create_verified_email(
    email="john@example.com",
    company_id="comp_abc123",
    verified_by="admin@example.com",
    verification_method=VerificationMethod.LINK_CLICK,
    first_approver_id="john-cfo"
)

# Check if email matches
email_hash = VerifiedEmail.compute_email_hash("john@example.com")
# Use email_hash to query DynamoDB

# Track usage
verified_email.increment_usage()
"""
