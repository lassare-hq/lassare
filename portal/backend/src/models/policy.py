"""
Approval Policy Model

Represents an approval policy within a project.
Policies define which approvers handle requests and escalation behavior.

DynamoDB Schema:
- PK: PROJECT#{project_id}
- SK: POLICY#{policy_id}

Implements: Policy management model
"""

from enum import Enum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

if TYPE_CHECKING:
    from portal.backend.src.models.approver import Approver


class PolicyStatus(str, Enum):
    """
    Policy lifecycle status.

    - active: Policy is available for use
    - removed: Soft-deleted, kept for audit trail
    """

    ACTIVE = "active"
    REMOVED = "removed"


class PolicyApproverType(str, Enum):
    """
    Policy approver type classification.

    Policies can only contain one type of approver:
    - PERSON: Policy has Person approver(s) - notified via email/Slack
    - SYSTEM: Policy has exactly 1 System approver - notified via webhook
    - UNKNOWN: Approver types not yet resolved (lazy computation)

    Rules:
    - A policy cannot mix Person and System approvers
    - System policies must have exactly 1 approver
    - Escalation targets must always be Person(s)
    """

    PERSON = "person"
    SYSTEM = "system"
    UNKNOWN = "unknown"


class UrgencyLevel(str, Enum):
    """
    Urgency levels for approval policies.

    Determines timeout behavior (percentage-based timing):
    - critical: 10 minutes total (reminder @ 5min, escalation @ 8min)
    - standard: 2.5 hours total (reminder @ 75min, escalation @ 120min)
    - extended: 48 hours total (reminder @ 24h, escalation @ 38.4h)

    Timing formula:
    - Reminder: 50% of expiry window
    - Escalation: 80% of expiry window
    """

    CRITICAL = "critical"
    STANDARD = "standard"
    EXTENDED = "extended"


class EscalationConfig(BaseModel):
    """
    Escalation configuration for a policy.

    Timing is now percentage-based (50% reminder, 80% escalation)
    and determined by the urgency level, not custom minutes.
    """

    model_config = ConfigDict(populate_by_name=True)

    approvers: list[str] = Field(
        default_factory=list,
        description="Escalation approver IDs (references Approver Directory)",
    )


class Policy(BaseModel):
    """
    Approval Policy for a project.

    Defines which approvers handle requests and how escalation works.

    Example:
        policy = Policy(
            policy_id="high-value",
            project_id="proj_trading",
            company_id="comp_acme",
            display_name="High Value Trades (>$1M)",
            approvers=["john-cfo", "finance-team"],
            escalation=EscalationConfig(
                approvers=["board-audit"],
                reminder_minutes=5,
                escalation_minutes=30
            ),
            urgency=UrgencyLevel.CRITICAL
        )
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    policy_id: str = Field(
        ...,
        alias="policyId",
        min_length=1,
        max_length=50,
        description="Unique policy ID within project (e.g., 'default', 'high-value')",
    )
    project_id: str = Field(
        ...,
        alias="projectId",
        description="Parent project ID",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (for validation)",
    )

    # Display
    display_name: str = Field(
        ...,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="Human-readable policy name",
    )
    description: str | None = Field(
        default=None,
        max_length=500,
        description="Optional policy description",
    )

    # Approvers (references to Approver Directory)
    approvers: list[str] = Field(
        ...,
        min_length=1,
        description="Primary approver IDs (references Approver Directory)",
    )

    # Escalation
    escalation: EscalationConfig | None = Field(
        default=None,
        description="Escalation configuration (optional)",
    )

    # Urgency and timing
    urgency: UrgencyLevel = Field(
        default=UrgencyLevel.STANDARD,
        description="Urgency level (affects timeouts)",
    )
    reminder_enabled: bool = Field(
        default=True,
        alias="reminderEnabled",
        description="Whether to send reminder notifications before escalation",
    )

    # Metadata
    status: PolicyStatus = Field(
        default=PolicyStatus.ACTIVE,
        description="Policy status (active or removed for soft delete)",
    )
    is_default: bool = Field(
        default=False,
        alias="isDefault",
        description="Whether this is the default policy for the project",
    )
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp")
    created_by: str = Field(..., alias="createdBy", description="Email of creator")
    updated_at: str | None = Field(
        default=None, alias="updatedAt", description="ISO 8601 timestamp of last update"
    )
    removed_at: str | None = Field(
        default=None, alias="removedAt", description="ISO 8601 timestamp when soft-deleted"
    )
    removed_by: str | None = Field(
        default=None, alias="removedBy", description="Email of user who removed the policy"
    )

    @field_validator("policy_id")
    @classmethod
    def validate_policy_id(cls, v: str) -> str:
        """Validate policy_id format (slug-like)."""
        import re

        if not re.match(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$", v):
            raise ValueError(
                "policy_id must be lowercase alphanumeric with hyphens, "
                "cannot start or end with hyphen"
            )
        return v

    @field_validator("urgency", mode="before")
    @classmethod
    def validate_urgency(cls, v: Any) -> UrgencyLevel:
        """Validate urgency is a valid UrgencyLevel."""
        if isinstance(v, str):
            return UrgencyLevel(v)
        return v

    def get_timeout_config(self) -> dict[str, int | None]:
        """
        Get timeout configuration based on urgency level.

        Timing is percentage-based:
        - Reminder: 50% of expiry window (if reminder_enabled)
        - Escalation: 80% of expiry window (if escalation approvers exist)

        Returns:
            Dict with expire_minutes, reminder_minutes, escalation_minutes
        """
        # Expiry times by urgency
        expire_minutes_by_urgency = {
            UrgencyLevel.CRITICAL: 10,
            UrgencyLevel.STANDARD: 150,  # 2.5 hours
            UrgencyLevel.EXTENDED: 2880,  # 48 hours
        }

        expire_minutes = expire_minutes_by_urgency.get(
            self.urgency, expire_minutes_by_urgency[UrgencyLevel.STANDARD]
        )

        # Percentage-based timing
        reminder_minutes = int(expire_minutes * 0.5) if self.reminder_enabled else None
        escalation_minutes = (
            int(expire_minutes * 0.8)
            if self.escalation and self.escalation.approvers
            else None
        )

        return {
            "expire_minutes": expire_minutes,
            "reminder_minutes": reminder_minutes,
            "escalation_minutes": escalation_minutes,
        }

    def compute_approver_type(
        self, approvers_lookup: dict[str, "Approver"]
    ) -> PolicyApproverType:
        """
        Compute the policy's approver type based on the approvers assigned.

        This is a lazy computation - the Gateway calls this when processing a request
        to determine delivery behavior.

        Args:
            approvers_lookup: Dict mapping approver_id to Approver objects

        Returns:
            PolicyApproverType (PERSON, SYSTEM, or UNKNOWN if not resolvable)

        Raises:
            ValueError: If policy has mixed approver types (Person + System)
        """
        from portal.backend.src.models.approver import ApproverType

        if not self.approvers:
            return PolicyApproverType.UNKNOWN

        has_person = False
        has_system = False

        for approver_id in self.approvers:
            approver = approvers_lookup.get(approver_id)
            if approver is None:
                continue  # Skip unresolved approvers

            if approver.approver_type == ApproverType.PERSON:
                has_person = True
            elif approver.approver_type == ApproverType.SYSTEM:
                has_system = True

        # Validate: cannot mix types
        if has_person and has_system:
            raise ValueError(
                f"Policy '{self.policy_id}' cannot contain both Person and System approvers"
            )

        if has_system:
            return PolicyApproverType.SYSTEM
        elif has_person:
            return PolicyApproverType.PERSON
        else:
            return PolicyApproverType.UNKNOWN

    def is_system_approver_policy(
        self, approvers_lookup: dict[str, "Approver"]
    ) -> bool:
        """
        Check if this policy uses a System Approver.

        Helper method for Gateway to determine if webhook delivery logic applies.

        Args:
            approvers_lookup: Dict mapping approver_id to Approver objects

        Returns:
            True if policy has a System approver, False otherwise
        """
        return self.compute_approver_type(approvers_lookup) == PolicyApproverType.SYSTEM

    def should_skip_reminders(
        self, approvers_lookup: dict[str, "Approver"]
    ) -> bool:
        """
        Check if reminders should be skipped for this policy.

        System Approver policies skip reminders (pointless for automated systems).
        Person Approver policies send reminders unless reminder_enabled=False.

        Args:
            approvers_lookup: Dict mapping approver_id to Approver objects

        Returns:
            True if reminders should be skipped
        """
        if not self.reminder_enabled:
            return True

        # Skip reminders for System Approver policies
        return self.is_system_approver_policy(approvers_lookup)

    def has_valid_escalation(
        self, approvers_lookup: dict[str, "Approver"]
    ) -> bool:
        """
        Check if escalation is properly configured.

        Escalation targets must be Person approvers only.

        Args:
            approvers_lookup: Dict mapping approver_id to Approver objects

        Returns:
            True if escalation is configured with valid Person approver(s)
        """
        from portal.backend.src.models.approver import ApproverType

        if not self.escalation or not self.escalation.approvers:
            return False

        for approver_id in self.escalation.approvers:
            approver = approvers_lookup.get(approver_id)
            if approver is None:
                continue  # Skip unresolved

            # Escalation targets must be Person type
            if approver.approver_type != ApproverType.PERSON:
                return False

        # At least one valid Person escalation target
        return any(
            approvers_lookup.get(aid) is not None
            and approvers_lookup[aid].approver_type == ApproverType.PERSON
            for aid in self.escalation.approvers
        )


# Example usage:
"""
from portal.backend.src.models.policy import Policy, EscalationConfig, UrgencyLevel
from datetime import datetime, UTC

# Create a high-value policy with escalation
policy = Policy(
    policy_id="high-value",
    project_id="proj_trading",
    company_id="comp_acme",
    display_name="High Value Trades (>$1M)",
    approvers=["john-cfo", "finance-team"],
    escalation=EscalationConfig(approvers=["board-audit"]),
    urgency=UrgencyLevel.CRITICAL,
    reminder_enabled=True,  # Default
    is_default=False,
    created_at=datetime.now(UTC).isoformat(),
    created_by="admin@acme.com"
)

# Check timeout configuration (percentage-based)
timeouts = policy.get_timeout_config()
# {
#     "expire_minutes": 10,      # Critical = 10 min
#     "reminder_minutes": 5,     # 50% of 10 = 5 min
#     "escalation_minutes": 8,   # 80% of 10 = 8 min
# }
"""
