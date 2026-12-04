"""
Email Suppression Model

EmailSuppression model for tracking bounced/complained email addresses.

Tracks:
- Hard bounces (permanent failures - mailbox doesn't exist)
- Soft bounces (temporary failures - mailbox full, server down)
- Complaints (spam reports)

SES bounce/complaint handling prevents damage to sender reputation.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class SuppressionType(str, Enum):
    """Email suppression types."""

    HARD_BOUNCE = "hard_bounce"
    SOFT_BOUNCE = "soft_bounce"
    COMPLAINT = "complaint"


@dataclass
class EmailSuppression:
    """
    Model for suppressed email addresses.

    Attributes:
        email_address: Email address to suppress
        suppression_type: Reason for suppression (hard_bounce, soft_bounce, complaint)
        bounce_count: Number of times this email has bounced
        first_bounce_time: Timestamp of first bounce/complaint
        last_bounce_time: Timestamp of most recent bounce/complaint
        reason: Human-readable reason from SES notification
        created_at: When this suppression was created
        company_id: Company this email belongs to (for multi-tenancy)
    """

    email_address: str
    suppression_type: SuppressionType
    bounce_count: int
    first_bounce_time: datetime
    last_bounce_time: datetime
    reason: str
    created_at: datetime
    company_id: str

    # Optional fields
    pk: str | None = None  # DynamoDB partition key
    sk: str | None = None  # DynamoDB sort key

    def __post_init__(self):
        """Generate DynamoDB keys if not provided."""
        if self.pk is None:
            self.pk = f"EMAIL#{self.email_address}"
        if self.sk is None:
            self.sk = "SUPPRESSION"

    def to_dynamodb_item(self) -> dict:
        """
        Convert to DynamoDB item format.

        Returns:
            Dict suitable for DynamoDB put_item operation
        """
        return {
            "PK": self.pk,
            "SK": self.sk,
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"EMAIL_SUPPRESSION#{self.suppression_type.value}#{self.email_address}",
            "email_address": self.email_address,
            "suppression_type": self.suppression_type.value,
            "bounce_count": self.bounce_count,
            "first_bounce_time": self.first_bounce_time.isoformat(),
            "last_bounce_time": self.last_bounce_time.isoformat(),
            "reason": self.reason,
            "created_at": self.created_at.isoformat(),
            "company_id": self.company_id,
            "entity_type": "EMAIL_SUPPRESSION",
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "EmailSuppression":
        """
        Create EmailSuppression from DynamoDB item.

        Args:
            item: DynamoDB item dict

        Returns:
            EmailSuppression instance
        """
        return cls(
            pk=item["PK"],
            sk=item["SK"],
            email_address=item["email_address"],
            suppression_type=SuppressionType(item["suppression_type"]),
            bounce_count=int(item["bounce_count"]),
            first_bounce_time=datetime.fromisoformat(item["first_bounce_time"]),
            last_bounce_time=datetime.fromisoformat(item["last_bounce_time"]),
            reason=item["reason"],
            created_at=datetime.fromisoformat(item["created_at"]),
            company_id=item["company_id"],
        )

    def is_hard_bounce(self) -> bool:
        """Check if this is a hard bounce (permanent failure)."""
        return self.suppression_type == SuppressionType.HARD_BOUNCE

    def is_soft_bounce(self) -> bool:
        """Check if this is a soft bounce (temporary failure)."""
        return self.suppression_type == SuppressionType.SOFT_BOUNCE

    def is_complaint(self) -> bool:
        """Check if this is a spam complaint."""
        return self.suppression_type == SuppressionType.COMPLAINT

    def should_suppress(self) -> bool:
        """
        Determine if email should be suppressed.

        Rules:
        - Hard bounces: Always suppress
        - Complaints: Always suppress
        - Soft bounces: Suppress after 3 attempts
        """
        if self.is_hard_bounce() or self.is_complaint():
            return True

        if self.is_soft_bounce() and self.bounce_count >= 3:
            return True

        return False
