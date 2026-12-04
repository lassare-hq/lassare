"""
Settings Validators

Configuration validation for CompanySettings and ProjectSettings.

Provides:
- CompanySettingsValidator: Validates company configuration (timezone, channels, escalation)
- ProjectSettingsValidator: Validates project configuration with company_id reference checks
- ValidationError: Structured error response for API layer

Key Features:
- IANA timezone validation using zoneinfo (Python 3.9+)
- Channel identifier format validation (email:*, slack:C*, slack_user:U*)
- Escalation policy structure validation
- Immutability enforcement (company_id, project_id)
- Graceful degradation support for invalid legacy data
"""

import re
from collections.abc import Callable
from zoneinfo import ZoneInfo, available_timezones

from pydantic import BaseModel, Field

from src.models.company_settings import CompanySettings
from src.models.escalation_policy import EscalationPolicy
from src.models.project_settings import ProjectSettings


class ValidationErrorDetail(BaseModel):
    """Single field validation error."""

    field: str = Field(..., description="Field name or path (e.g., 'default_timezone', 'default_channels[0]')")
    error: str = Field(..., description="Human-readable error message for this field")


class ValidationResult(BaseModel):
    """Result of validation operation."""

    valid: bool = Field(..., description="True if validation passed")
    errors: list[ValidationErrorDetail] = Field(default_factory=list, description="List of validation errors")

    def add_error(self, field: str, error: str) -> None:
        """Add a validation error."""
        self.valid = False
        self.errors.append(ValidationErrorDetail(field=field, error=error))

    def has_errors(self) -> bool:
        """Check if there are validation errors."""
        return not self.valid or len(self.errors) > 0


class CompanySettingsValidator:
    """
    Validator for CompanySettings.

    Validates:
    - company_id format and immutability
    - default_timezone (IANA timezone database)
    - default_channels (channel identifier format)
    - default_escalation_policy structure
    """

    # Regex patterns for validation
    COMPANY_ID_PATTERN = re.compile(r"^[a-z0-9-]{3,50}$")
    EMAIL_CHANNEL_PATTERN = re.compile(r"^email:.+@.+\..+$")
    SLACK_CHANNEL_PATTERN = re.compile(r"^slack:C[A-Z0-9]+$")
    SLACK_USER_PATTERN = re.compile(r"^slack_user:U[A-Z0-9]+$")

    @classmethod
    def validate_company_id(cls, company_id: str, result: ValidationResult) -> None:
        """
        Validate company_id format.

        Format: ^[a-z0-9-]{3,50}$
        """
        if not cls.COMPANY_ID_PATTERN.match(company_id):
            result.add_error(
                "company_id",
                f"Invalid company_id format: '{company_id}'. "
                f"Must be lowercase alphanumeric with hyphens, 3-50 characters.",
            )

    @classmethod
    def validate_timezone(cls, timezone: str, result: ValidationResult) -> None:
        """
        Validate timezone against IANA timezone database.

        Uses Python 3.9+ zoneinfo for validation.
        """
        try:
            # Attempt to load timezone
            ZoneInfo(timezone)
        except Exception:
            # Check if it's in the available timezones set
            available = available_timezones()
            if timezone not in available:
                result.add_error(
                    "default_timezone",
                    f"Invalid timezone: '{timezone}'. Must be valid IANA timezone string "
                    f"(e.g., 'America/New_York', 'Europe/Rome', 'UTC').",
                )

    @classmethod
    def validate_channel_identifier(cls, channel: str, field_path: str, result: ValidationResult) -> None:
        """
        Validate channel identifier format.

        Formats:
        - email:{email} (e.g., email:user@example.com)
        - slack:{channel_id} (e.g., slack:C123456)
        - slack_user:{user_id} (e.g., slack_user:U123456)
        """
        if not (
            cls.EMAIL_CHANNEL_PATTERN.match(channel)
            or cls.SLACK_CHANNEL_PATTERN.match(channel)
            or cls.SLACK_USER_PATTERN.match(channel)
        ):
            result.add_error(
                field_path,
                f"Invalid channel identifier: '{channel}'. "
                f"Format must be: email:example@domain.com, slack:C*, or slack_user:U*.",
            )

    @classmethod
    def validate_channel_type(cls, channel_type: str, field_path: str, result: ValidationResult) -> None:
        """
        Validate channel type (not identifier).

        Valid channel types: "slack", "email"
        This is for default_channels which specifies channel types, not specific identifiers.
        """
        valid_types = ["slack", "email"]
        if channel_type not in valid_types:
            result.add_error(
                field_path, f"Invalid channel type: '{channel_type}'. Must be one of: {', '.join(valid_types)}"
            )

    @classmethod
    def validate_channels(cls, channels: list[str], field_name: str, result: ValidationResult) -> None:
        """
        Validate array of channel types (for default_channels field).

        For identifiers (like in assignees), use validate_channel_identifier instead.
        """
        for idx, channel in enumerate(channels):
            cls.validate_channel_type(channel, f"{field_name}[{idx}]", result)

    @classmethod
    def validate_escalation_policy(cls, policy: EscalationPolicy | None, result: ValidationResult) -> None:
        """
        Validate escalation policy structure.

        The EscalationPolicy model already has Pydantic validators, but we add
        additional checks here for explicit error messages.
        """
        if policy is None:
            return

        # Validate secondary_approver if present
        if policy.secondary_approver:
            # Pydantic validator already checks format, but we can add more checks if needed
            pass

        # Validate urgency_overrides if present
        if policy.urgency_overrides:
            for urgency, profile in policy.urgency_overrides.items():
                # Check if timing values make sense (already validated by Pydantic)
                # Additional checks can be added here
                if profile.reminder_minutes >= profile.escalation_minutes:
                    result.add_error(
                        f"escalation_policy.urgency_overrides.{urgency.value}.reminder_minutes",
                        f"Reminder must occur before escalation "
                        f"(reminder: {profile.reminder_minutes}, escalation: {profile.escalation_minutes})",
                    )
                if profile.escalation_minutes >= profile.expiry_minutes:
                    result.add_error(
                        f"escalation_policy.urgency_overrides.{urgency.value}.escalation_minutes",
                        f"Escalation must occur before expiry "
                        f"(escalation: {profile.escalation_minutes}, expiry: {profile.expiry_minutes})",
                    )

    @classmethod
    def validate_create(cls, settings: CompanySettings) -> ValidationResult:
        """
        Validate CompanySettings on creation.

        Validates all fields.
        """
        result = ValidationResult(valid=True)

        # Validate company_id
        cls.validate_company_id(settings.company_id, result)

        # Validate timezone
        cls.validate_timezone(settings.default_timezone, result)

        # Validate channels
        cls.validate_channels(settings.default_channels, "default_channels", result)

        # Validate escalation policy if present
        if settings.default_escalation_policy:
            cls.validate_escalation_policy(settings.default_escalation_policy, result)

        return result

    @classmethod
    def validate_update(
        cls, settings: CompanySettings, existing_settings: CompanySettings | None = None
    ) -> ValidationResult:
        """
        Validate CompanySettings on update.

        Validates:
        - Changed fields only (partial updates supported)
        - Immutability: company_id cannot change

        Args:
            settings: New settings values
            existing_settings: Current settings (to check immutability)
        """
        result = ValidationResult(valid=True)

        # Check immutability if existing settings provided
        if existing_settings and settings.company_id != existing_settings.company_id:
            result.add_error(
                "company_id",
                f"Cannot change company_id after creation "
                f"(current: '{existing_settings.company_id}', attempted: '{settings.company_id}')",
            )
            return result  # Stop validation if immutability violated

        # Validate all fields (in partial update, only changed fields would be present)
        cls.validate_company_id(settings.company_id, result)
        cls.validate_timezone(settings.default_timezone, result)
        cls.validate_channels(settings.default_channels, "default_channels", result)

        if settings.default_escalation_policy:
            cls.validate_escalation_policy(settings.default_escalation_policy, result)

        return result


class ProjectSettingsValidator:
    """
    Validator for ProjectSettings.

    Validates:
    - project_id format and immutability
    - company_id reference integrity and immutability
    - notification_channels (same rules as CompanySettings)
    - escalation_policy (same rules as CompanySettings)
    - Allows null/empty overrides (inherits company defaults)
    """

    # Regex patterns for validation
    PROJECT_ID_PATTERN = re.compile(r"^[a-z0-9-_]{3,100}$")

    @classmethod
    def validate_project_id(cls, project_id: str, result: ValidationResult) -> None:
        """
        Validate project_id format.

        Format: ^[a-z0-9-_]{3,100}$
        """
        if not cls.PROJECT_ID_PATTERN.match(project_id):
            result.add_error(
                "project_id",
                f"Invalid project_id format: '{project_id}'. "
                f"Must be lowercase alphanumeric with hyphens/underscores, 3-100 characters.",
            )

    @classmethod
    def validate_company_id_exists(
        cls, company_id: str, result: ValidationResult, company_exists_check: Callable | None = None
    ) -> None:
        """
        Validate company_id reference integrity.

        Args:
            company_id: Company ID to validate
            result: ValidationResult to update
            company_exists_check: Optional callable that returns True if company exists
                                 (e.g., lambda cid: repository.company_exists(cid))
        """
        # First validate format
        CompanySettingsValidator.validate_company_id(company_id, result)

        # Then check existence if checker provided
        if company_exists_check and not company_exists_check(company_id):
            result.add_error(
                "company_id", f"Company not found: '{company_id}'. Company must exist before creating project settings."
            )

    @classmethod
    def validate_create(
        cls, settings: ProjectSettings, company_exists_check: Callable | None = None
    ) -> ValidationResult:
        """
        Validate ProjectSettings on creation.

        Validates:
        - project_id format
        - company_id format and existence
        - notification_channels (if present)
        - escalation_policy (if present)

        Args:
            settings: ProjectSettings to validate
            company_exists_check: Optional callable to check if company exists
        """
        result = ValidationResult(valid=True)

        # Validate project_id
        cls.validate_project_id(settings.project_id, result)

        # Validate company_id reference
        cls.validate_company_id_exists(settings.company_id, result, company_exists_check)

        # Validate notification_channels if present (null/empty allowed)
        if settings.notification_channels is not None:
            if len(settings.notification_channels) == 0:
                # Empty array explicitly allowed (disables notifications)
                pass
            else:
                CompanySettingsValidator.validate_channels(
                    settings.notification_channels, "notification_channels", result
                )

        # Validate escalation_policy if present (null allowed)
        if settings.escalation_policy is not None:
            CompanySettingsValidator.validate_escalation_policy(settings.escalation_policy, result)

        # Validate timezone if present (null allowed)
        if settings.timezone is not None:
            CompanySettingsValidator.validate_timezone(settings.timezone, result)

        return result

    @classmethod
    def validate_update(
        cls,
        settings: ProjectSettings,
        existing_settings: ProjectSettings | None = None,
        company_exists_check: Callable | None = None,
    ) -> ValidationResult:
        """
        Validate ProjectSettings on update.

        Validates:
        - Immutability: project_id and company_id cannot change
        - Changed fields only

        Args:
            settings: New settings values
            existing_settings: Current settings (to check immutability)
            company_exists_check: Optional callable to check if company exists
        """
        result = ValidationResult(valid=True)

        # Check immutability if existing settings provided
        if existing_settings:
            if settings.project_id != existing_settings.project_id:
                result.add_error(
                    "project_id",
                    f"Cannot change project_id after creation "
                    f"(current: '{existing_settings.project_id}', attempted: '{settings.project_id}')",
                )

            if settings.company_id != existing_settings.company_id:
                result.add_error(
                    "company_id",
                    f"Cannot change company_id after creation "
                    f"(current: '{existing_settings.company_id}', attempted: '{settings.company_id}')",
                )

            if result.has_errors():
                return result  # Stop validation if immutability violated

        # Validate all fields
        cls.validate_project_id(settings.project_id, result)
        cls.validate_company_id_exists(settings.company_id, result, company_exists_check)

        if settings.notification_channels is not None:
            if len(settings.notification_channels) > 0:
                CompanySettingsValidator.validate_channels(
                    settings.notification_channels, "notification_channels", result
                )

        if settings.escalation_policy is not None:
            CompanySettingsValidator.validate_escalation_policy(settings.escalation_policy, result)

        if settings.timezone is not None:
            CompanySettingsValidator.validate_timezone(settings.timezone, result)

        return result
