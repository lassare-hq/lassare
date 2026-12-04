from pydantic import BaseModel, ConfigDict, Field

from src.models.escalation_policy import EscalationPolicy


class CompanySettings(BaseModel):
    """
    Company-level configuration settings.

    Minimal version with default_timezone and default_channels.
    Extended with escalation_policy fields.
    """

    model_config = ConfigDict(populate_by_name=True)

    company_id: str = Field(..., alias="companyId")

    # Phase 3 MVP fields
    default_channels: list[str] = Field(
        ..., alias="defaultChannels", description="Default notification channels: e.g. ['slack', 'email']"
    )
    default_timezone: str = Field(
        ...,
        alias="defaultTimezone",
        description="IANA timezone for timestamp display: e.g. 'Europe/Rome', 'America/New_York'",
    )

    # Timestamps
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp")
    updated_at: str = Field(..., alias="updatedAt", description="ISO 8601 timestamp")

    # Phase 4 fields
    default_escalation_policy: EscalationPolicy | None = Field(
        default=None,
        alias="defaultEscalationPolicy",
        description="Escalation policy with secondary_approver and urgency_overrides",
    )
    default_language: str | None = Field(
        default=None,
        alias="defaultLanguage",
        description="Phase 2+: Company language preference: e.g. 'en-US', 'it-IT', 'es-MX'",
    )

    # Log verbosity control (Lassare ops setting, set via Admin backend)
    log_verbosity: str | None = Field(
        default=None,
        alias="logVerbosity",
        description="Log verbosity level: 'minimal' (errors only), 'standard' (default), 'verbose' (full debug). Set by Lassare ops via Admin backend.",
    )
