"""
Configuration Service

Business logic for retrieving and managing company/project settings.

- ConfigService.get_company_settings (retrieve company settings for timezone/channel resolution)
- Settings resolution with precedence
- Graceful degradation for invalid legacy data

Responsibilities:
- Retrieve CompanySettings for timezone and channel configuration
- Resolve settings precedence: Project > Company > System defaults
- Cache settings for performance
- Validate settings and fall back to defaults if invalid (graceful degradation)
"""

import logging
from datetime import UTC, datetime
from typing import Any

from src.models.company_settings import CompanySettings
from src.models.project_settings import ProjectSettings
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.utils.exceptions import NotFoundError
from src.utils.observability import MetricsService, MetricUnit
from src.validators.settings_validator import CompanySettingsValidator, ProjectSettingsValidator

logger = logging.getLogger(__name__)

# System defaults (fallback if no company/project settings)
DEFAULT_TIMEZONE = "UTC"
DEFAULT_CHANNELS = ["email"]
DEFAULT_LANGUAGE = "en-US"

# Lambda-global cache (survives across invocations in same container)
# Module-level cache shared across all ConfigService instances
# Format: {cache_key: (data, cached_at)}
_GLOBAL_SETTINGS_CACHE: dict[str, tuple[Any, datetime]] = {}
_CACHE_TTL_SECONDS = 300  # 5 minutes


class ConfigService:
    """Service for managing configuration settings."""

    def __init__(
        self,
        company_settings_repo: CompanySettingsRepository,
        project_settings_repo: ProjectSettingsRepository,
        metrics_service: MetricsService | None = None,
    ):
        self.company_settings_repo = company_settings_repo
        self.project_settings_repo = project_settings_repo
        self.metrics_service = metrics_service or MetricsService()
        # Cache is now module-level (Lambda-global)
        # No instance-level cache needed - use _GLOBAL_SETTINGS_CACHE

    def get_company_settings(self, company_id: str) -> CompanySettings:
        """
        Get company settings by company ID with graceful degradation.

        Validates settings and falls back to system defaults if invalid.
        Logs warnings and emits CloudWatch metric config.validation.legacy_invalid.

        Args:
            company_id: Company ID

        Returns:
            CompanySettings object (potentially with corrected values)

        Raises:
            NotFoundError: If company settings not found
        """
        # Check cache (module-level cache)
        cache_key = f"company:{company_id}"
        if cache_key in _GLOBAL_SETTINGS_CACHE:
            cached_data, cached_at = _GLOBAL_SETTINGS_CACHE[cache_key]
            if (datetime.now(UTC) - cached_at).total_seconds() < _CACHE_TTL_SECONDS:
                return cached_data

        # Fetch from repository
        settings = self.company_settings_repo.get(company_id)

        # Validate settings (graceful degradation)
        validation_result = CompanySettingsValidator.validate_create(settings)

        if validation_result.has_errors():
            # Log warning for each invalid field
            logger.warning(
                f"Invalid CompanySettings for company_id={company_id} (graceful degradation applied)",
                extra={
                    "company_id": company_id,
                    "validation_errors": [err.model_dump() for err in validation_result.errors],
                },
            )

            # Emit CloudWatch metric for each invalid field
            for error in validation_result.errors:
                self.metrics_service.put_metric(
                    metric_name="config.validation.legacy_invalid",
                    value=1.0,
                    unit=MetricUnit.COUNT,
                    dimensions={"company_id": company_id, "field_name": error.field, "error_type": "invalid_value"},
                )

            # Apply defaults for invalid fields
            if any(err.field == "default_timezone" for err in validation_result.errors):
                logger.warning(f"Using default timezone '{DEFAULT_TIMEZONE}' for company {company_id}")
                settings.default_timezone = DEFAULT_TIMEZONE

            if any(err.field.startswith("default_channels") for err in validation_result.errors):
                logger.warning(f"Using default channels {DEFAULT_CHANNELS} for company {company_id}")
                settings.default_channels = DEFAULT_CHANNELS

            # Note: Do NOT raise exception - gracefully continue with corrected values

        # Cache the result (module-level cache)
        _GLOBAL_SETTINGS_CACHE[cache_key] = (settings, datetime.now(UTC))

        return settings

    def get_project_settings(self, project_id: str, company_id: str) -> ProjectSettings | None:
        """
        Get project settings by project ID with graceful degradation.

        Validates settings and falls back to CompanySettings if invalid.
        Logs warnings and emits CloudWatch metric config.validation.project_fallback.

        Args:
            project_id: Project ID
            company_id: Company ID (for multi-tenancy)

        Returns:
            ProjectSettings object or None if not found (or invalid with fallback to CompanySettings)
        """
        # Check cache (module-level cache)
        cache_key = f"project:{project_id}"
        if cache_key in _GLOBAL_SETTINGS_CACHE:
            cached_data, cached_at = _GLOBAL_SETTINGS_CACHE[cache_key]
            if (datetime.now(UTC) - cached_at).total_seconds() < _CACHE_TTL_SECONDS:
                return cached_data

        # Fetch from repository
        settings = self.project_settings_repo.get(project_id, company_id)

        if not settings:
            return None

        # Validate settings (graceful degradation)
        validation_result = ProjectSettingsValidator.validate_create(settings)

        if validation_result.has_errors():
            # Log warning for each invalid field
            logger.warning(
                f"Invalid ProjectSettings for project_id={project_id} (falling back to CompanySettings)",
                extra={
                    "project_id": project_id,
                    "company_id": company_id,
                    "validation_errors": [err.model_dump() for err in validation_result.errors],
                },
            )

            # Emit CloudWatch metric for project fallback
            for error in validation_result.errors:
                self.metrics_service.put_metric(
                    metric_name="config.validation.project_fallback",
                    value=1.0,
                    unit=MetricUnit.COUNT,
                    dimensions={"company_id": company_id, "project_id": project_id, "field_name": error.field},
                )

            # Return None to trigger fallback to CompanySettings (precedence)
            logger.info(f"Returning None for invalid ProjectSettings {project_id} to fallback to CompanySettings")
            return None

        # Cache the result (module-level cache)
        _GLOBAL_SETTINGS_CACHE[cache_key] = (settings, datetime.now(UTC))

        return settings

    def resolve_settings(self, project_id: str, company_id: str) -> dict[str, Any]:
        """
        Resolve effective settings with precedence: Project > Company > System defaults.

        Phase 4 implementation - full precedence resolution.
        Phase 3 MVP: Returns company settings only.

        Args:
            project_id: Project ID
            company_id: Company ID

        Returns:
            Dict with resolved settings:
                - timezone: str
                - channels: List[str]
                - language: str (Phase 2+)
                - escalation_policy: Dict
        """
        # Get company settings (required)
        try:
            company_settings = self.get_company_settings(company_id)
        except NotFoundError:
            # Fallback to system defaults if company not found
            return {
                "timezone": DEFAULT_TIMEZONE,
                "channels": DEFAULT_CHANNELS,
                "language": DEFAULT_LANGUAGE,
                "escalation_policy": None,
            }

        # Get project settings (optional)
        project_settings = self.get_project_settings(project_id, company_id)

        # Resolve with precedence: Project > Company > System defaults
        resolved = {
            "timezone": company_settings.default_timezone or DEFAULT_TIMEZONE,
            "channels": company_settings.default_channels or DEFAULT_CHANNELS,
            "language": company_settings.default_language or DEFAULT_LANGUAGE,
            "escalation_policy": company_settings.default_escalation_policy,
        }

        # Override with project settings if present
        if project_settings:
            if project_settings.notification_channels:
                resolved["channels"] = project_settings.notification_channels
            if project_settings.timezone:
                resolved["timezone"] = project_settings.timezone
            if project_settings.escalation_policy:
                resolved["escalation_policy"] = project_settings.escalation_policy

        return resolved

    def get_timezone(self, company_id: str) -> str:
        """
        Get timezone for a company (Phase 3 MVP helper).

        Args:
            company_id: Company ID

        Returns:
            IANA timezone string (e.g., "Europe/Rome", "America/New_York")
        """
        try:
            settings = self.get_company_settings(company_id)
            return settings.default_timezone
        except NotFoundError:
            return DEFAULT_TIMEZONE

    def get_channels(self, project_id: str | None, company_id: str) -> list[str]:
        """
        Get notification channels with precedence resolution.

        Args:
            project_id: Project ID (optional)
            company_id: Company ID

        Returns:
            List of channel names (e.g., ["slack", "email"])
        """
        if project_id:
            resolved = self.resolve_settings(project_id, company_id)
            return resolved["channels"]
        else:
            try:
                settings = self.get_company_settings(company_id)
                return settings.default_channels
            except NotFoundError:
                return DEFAULT_CHANNELS

    def resolve_escalation_policy(
        self, project_id: str | None, company_id: str, request_level_fallback: str | None = None
    ):
        """
        Resolve escalation policy with precedence.

        Precedence:
        1. Request-level fallback_approver (highest)
        2. ProjectSettings.escalation_policy
        3. CompanySettings.default_escalation_policy
        4. None (system will alert admin if escalation needed)

        Args:
            project_id: Project ID (optional)
            company_id: Company ID
            request_level_fallback: Request-level fallback approver string (e.g., "email:admin@company.com")

        Returns:
            EscalationPolicy or None
        """
        from src.models.escalation_policy import EscalationPolicy, SecondaryApprover

        # Level 1: Request-level fallback_approver (if provided)
        if request_level_fallback:
            try:
                secondary = SecondaryApprover.from_string(request_level_fallback)
                return EscalationPolicy(secondary_approver=secondary)
            except ValueError:
                # Invalid format, fall through to next level
                pass

        # Level 2: Project settings (if project_id provided)
        if project_id:
            project_settings = self.get_project_settings(project_id, company_id)
            if project_settings and project_settings.escalation_policy:
                return project_settings.escalation_policy

        # Level 3: Company settings
        try:
            company_settings = self.get_company_settings(company_id)
            if company_settings.default_escalation_policy:
                return company_settings.default_escalation_policy
        except NotFoundError:
            pass

        # Level 4: No policy configured
        return None

    def resolve_secondary_approver(
        self, project_id: str | None, company_id: str, request_level_fallback: str | None = None
    ):
        """
        Resolve secondary approver with precedence.

        Args:
            project_id: Project ID (optional)
            company_id: Company ID
            request_level_fallback: Request-level fallback approver

        Returns:
            SecondaryApprover or None
        """
        policy = self.resolve_escalation_policy(project_id, company_id, request_level_fallback)
        if policy:
            return policy.secondary_approver
        return None

    def resolve_urgency_timing(self, urgency: str, project_id: str | None, company_id: str):
        """
        Resolve urgency timing profile with precedence.

        Precedence:
        1. ProjectSettings.escalation_policy.urgency_overrides
        2. CompanySettings.default_escalation_policy.urgency_overrides
        3. System defaults

        Args:
            urgency: Urgency level (critical/standard/extended)
            project_id: Project ID (optional)
            company_id: Company ID

        Returns:
            UrgencyTimingProfile
        """
        from src.models.escalation_policy import UrgencyLevel, get_timing_profile

        # Convert string to enum
        try:
            urgency_level = UrgencyLevel(urgency)
        except ValueError:
            # Invalid urgency, default to standard
            urgency_level = UrgencyLevel.STANDARD

        # Level 1: Project-level urgency overrides
        if project_id:
            project_settings = self.get_project_settings(project_id, company_id)
            if project_settings and project_settings.escalation_policy:
                profile = project_settings.escalation_policy.get_timing_profile(urgency_level)
                if profile:
                    return profile

        # Level 2: Company-level urgency overrides
        try:
            company_settings = self.get_company_settings(company_id)
            if company_settings.default_escalation_policy:
                profile = company_settings.default_escalation_policy.get_timing_profile(urgency_level)
                if profile:
                    return profile
        except NotFoundError:
            pass

        # Level 3: System defaults
        return get_timing_profile(urgency_level)

    def invalidate_cache(self, company_id: str | None = None, project_id: str | None = None) -> None:
        """
        Invalidate cache for specific company or project (module-level cache).

        Args:
            company_id: Company ID to invalidate (invalidates all if None)
            project_id: Project ID to invalidate
        """
        if company_id:
            cache_key = f"company:{company_id}"
            if cache_key in _GLOBAL_SETTINGS_CACHE:
                del _GLOBAL_SETTINGS_CACHE[cache_key]

        if project_id:
            cache_key = f"project:{project_id}"
            if cache_key in _GLOBAL_SETTINGS_CACHE:
                del _GLOBAL_SETTINGS_CACHE[cache_key]

        if not company_id and not project_id:
            # Invalidate all
            _GLOBAL_SETTINGS_CACHE.clear()
