"""
Timeout Policy Model

Timeout policy for decision requests with urgency-based timing.

Provides:
- Timestamp calculation from UrgencyTimingProfile
- Timeout state tracking (pending_reminder, pending_escalation, expired)
- Helpers for timeout monitoring

Urgency-based timeout and escalation behavior
"""

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.models.escalation_policy import UrgencyLevel, UrgencyTimingProfile, get_timing_profile

TimeoutState = Literal["pending_reminder", "pending_escalation", "pending_expiry", "expired"]


class TimeoutPolicy(BaseModel):
    """
    Calculated timeout policy for a decision request.

    Computed from UrgencyTimingProfile at request creation time.
    Stores reminder_at, escalate_at, expires_at timestamps.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Calculated timestamps
    reminder_at: str = Field(..., alias="reminderAt", description="ISO 8601 timestamp when reminder should be sent")
    escalate_at: str = Field(..., alias="escalateAt", description="ISO 8601 timestamp when escalation should trigger")
    expires_at: str = Field(..., alias="expiresAt", description="ISO 8601 timestamp when request expires")

    # Timing profile used
    urgency: UrgencyLevel = Field(..., description="Urgency level (critical/standard/extended)")

    @classmethod
    def from_urgency_profile(
        cls, urgency: UrgencyLevel, created_at: datetime, timing_profile: UrgencyTimingProfile | None = None
    ) -> "TimeoutPolicy":
        """
        Create TimeoutPolicy from urgency level and creation time.

        Args:
            urgency: Urgency level
            created_at: Request creation time
            timing_profile: Optional custom timing profile (uses system default if None)

        Returns:
            TimeoutPolicy with calculated timestamps
        """
        # Use provided profile or get system default
        if timing_profile is None:
            timing_profile = get_timing_profile(urgency)

        # Calculate timestamps
        reminder_at = created_at + timedelta(minutes=timing_profile.reminder_minutes)
        escalate_at = created_at + timedelta(minutes=timing_profile.escalation_minutes)
        expires_at = created_at + timedelta(minutes=timing_profile.expiry_minutes)

        return cls(
            reminder_at=reminder_at.isoformat(),
            escalate_at=escalate_at.isoformat(),
            expires_at=expires_at.isoformat(),
            urgency=urgency,
        )

    @classmethod
    def from_urgency_string(
        cls, urgency_str: str, created_at: datetime, timing_profile: UrgencyTimingProfile | None = None
    ) -> "TimeoutPolicy":
        """
        Create TimeoutPolicy from urgency string.

        Args:
            urgency_str: Urgency string ("critical", "standard", "extended")
            created_at: Request creation time
            timing_profile: Optional custom timing profile

        Returns:
            TimeoutPolicy with calculated timestamps
        """
        try:
            urgency = UrgencyLevel(urgency_str)
        except ValueError:
            # Default to standard if invalid
            urgency = UrgencyLevel.STANDARD

        return cls.from_urgency_profile(urgency, created_at, timing_profile)

    def get_current_state(self, current_time: datetime | None = None) -> TimeoutState:
        """
        Get current timeout state based on current time.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            TimeoutState enum value
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        reminder_dt = datetime.fromisoformat(self.reminder_at.replace("Z", "+00:00"))
        escalate_dt = datetime.fromisoformat(self.escalate_at.replace("Z", "+00:00"))
        expires_dt = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))

        if current_time >= expires_dt:
            return "expired"
        elif current_time >= escalate_dt:
            return "pending_expiry"
        elif current_time >= reminder_dt:
            return "pending_escalation"
        else:
            return "pending_reminder"

    def should_send_reminder(self, current_time: datetime | None = None) -> bool:
        """
        Check if reminder should be sent now.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            True if current time >= reminder_at
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        reminder_dt = datetime.fromisoformat(self.reminder_at.replace("Z", "+00:00"))
        return current_time >= reminder_dt

    def should_escalate(self, current_time: datetime | None = None) -> bool:
        """
        Check if escalation should trigger now.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            True if current time >= escalate_at
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        escalate_dt = datetime.fromisoformat(self.escalate_at.replace("Z", "+00:00"))
        return current_time >= escalate_dt

    def is_expired(self, current_time: datetime | None = None) -> bool:
        """
        Check if request has expired.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            True if current time >= expires_at
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        expires_dt = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
        return current_time >= expires_dt

    def time_until_reminder(self, current_time: datetime | None = None) -> timedelta:
        """
        Calculate time remaining until reminder.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            Timedelta (negative if past reminder time)
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        reminder_dt = datetime.fromisoformat(self.reminder_at.replace("Z", "+00:00"))
        return reminder_dt - current_time

    def time_until_escalation(self, current_time: datetime | None = None) -> timedelta:
        """
        Calculate time remaining until escalation.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            Timedelta (negative if past escalation time)
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        escalate_dt = datetime.fromisoformat(self.escalate_at.replace("Z", "+00:00"))
        return escalate_dt - current_time

    def time_until_expiry(self, current_time: datetime | None = None) -> timedelta:
        """
        Calculate time remaining until expiry.

        Args:
            current_time: Current time (defaults to now)

        Returns:
            Timedelta (negative if expired)
        """
        if current_time is None:
            current_time = datetime.now(UTC)

        expires_dt = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
        return expires_dt - current_time
