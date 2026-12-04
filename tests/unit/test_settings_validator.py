"""
Unit Tests for Settings Validators

Validation rules:
- CompanySettingsValidator
- ProjectSettingsValidator
"""

from datetime import UTC, datetime

import pytest

from src.models.company_settings import CompanySettings
from src.models.escalation_policy import (
    EscalationPolicy,
    SecondaryApprover,
    SecondaryApproverType,
    UrgencyLevel,
    UrgencyTimingProfile,
)
from src.models.project_settings import ProjectSettings
from src.validators.settings_validator import CompanySettingsValidator, ProjectSettingsValidator, ValidationResult


# Helper function to get current ISO timestamp
def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class TestCompanySettingsValidator:
    """Tests for CompanySettingsValidator."""

    # ============================================================
    # company_id validation tests
    # ============================================================

    def test_valid_company_id(self):
        """Valid company_id formats should pass."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_company_id("acme-corp-123", result)
        assert result.valid
        assert len(result.errors) == 0

    def test_invalid_company_id_uppercase(self):
        """company_id with uppercase should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_company_id("ACME-Corp", result)
        assert not result.valid
        assert len(result.errors) == 1
        assert result.errors[0].field == "company_id"
        assert "lowercase" in result.errors[0].error

    def test_invalid_company_id_too_short(self):
        """company_id shorter than 3 chars should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_company_id("ab", result)
        assert not result.valid
        assert len(result.errors) == 1
        assert "3-50 characters" in result.errors[0].error

    def test_invalid_company_id_special_chars(self):
        """company_id with invalid special characters should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_company_id("acme_corp@123", result)
        assert not result.valid
        assert len(result.errors) == 1

    # ============================================================
    # timezone validation tests
    # ============================================================

    def test_valid_timezones(self):
        """Valid IANA timezone strings should pass."""
        valid_timezones = ["America/New_York", "Europe/Rome", "UTC", "Asia/Tokyo", "Australia/Sydney"]
        for tz in valid_timezones:
            result = ValidationResult(valid=True)
            CompanySettingsValidator.validate_timezone(tz, result)
            assert result.valid, f"Timezone '{tz}' should be valid"
            assert len(result.errors) == 0

    def test_invalid_timezone(self):
        """Invalid timezone strings should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_timezone("Invalid/Zone", result)
        assert not result.valid
        assert len(result.errors) == 1
        assert result.errors[0].field == "default_timezone"
        assert "Invalid timezone" in result.errors[0].error

    def test_invalid_timezone_empty(self):
        """Empty timezone string should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_timezone("", result)
        assert not result.valid

    # ============================================================
    # channel identifier validation tests
    # ============================================================

    def test_valid_email_channel(self):
        """Valid email channel format should pass."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("email:user@example.com", "channels[0]", result)
        assert result.valid
        assert len(result.errors) == 0

    def test_valid_slack_channel(self):
        """Valid Slack channel format should pass."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("slack:C123456ABCD", "channels[0]", result)
        assert result.valid
        assert len(result.errors) == 0

    def test_valid_slack_user_channel(self):
        """Valid Slack user format should pass."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("slack_user:U987654WXYZ", "channels[0]", result)
        assert result.valid
        assert len(result.errors) == 0

    def test_invalid_channel_format_missing_prefix(self):
        """Channel without type prefix should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("user@example.com", "channels[0]", result)
        assert not result.valid
        assert "Invalid channel identifier" in result.errors[0].error

    def test_invalid_channel_format_wrong_prefix(self):
        """Channel with unknown prefix should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("sms:+1234567890", "channels[0]", result)
        assert not result.valid

    def test_invalid_slack_channel_lowercase(self):
        """Slack channel with lowercase ID should fail."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channel_identifier("slack:c123456", "channels[0]", result)
        assert not result.valid

    def test_validate_channels_multiple(self):
        """Multiple channel validation should report all errors with correct indices."""
        channels = [
            "email:valid@example.com",
            "invalid-channel",
            "slack:C123456",
            "email:bad-email",  # Invalid email format
        ]
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_channels(channels, "default_channels", result)

        assert not result.valid
        assert len(result.errors) >= 2  # At least 2 invalid channels
        # Check that error paths include array indices
        error_fields = [e.field for e in result.errors]
        assert any("default_channels[1]" in f for f in error_fields)

    # ============================================================
    # escalation policy validation tests
    # ============================================================

    def test_valid_escalation_policy(self):
        """Valid escalation policy should pass."""
        policy = EscalationPolicy(
            secondary_approver=SecondaryApprover(
                approver_type=SecondaryApproverType.EMAIL, approver_value="manager@example.com"
            ),
            urgency_overrides={
                UrgencyLevel.CRITICAL: UrgencyTimingProfile(reminder_minutes=2, escalation_minutes=5, expiry_minutes=10)
            },
        )
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_escalation_policy(policy, result)
        assert result.valid
        assert len(result.errors) == 0

    def test_escalation_policy_none_allowed(self):
        """None escalation policy should pass (optional field)."""
        result = ValidationResult(valid=True)
        CompanySettingsValidator.validate_escalation_policy(None, result)
        assert result.valid
        assert len(result.errors) == 0

    def test_invalid_escalation_policy_reminder_after_escalation(self):
        """Escalation policy with reminder >= escalation should fail at Pydantic validation."""
        from pydantic import ValidationError

        # Pydantic validates this at model instantiation time
        with pytest.raises(ValidationError) as exc_info:
            EscalationPolicy(
                secondary_approver=SecondaryApprover(
                    approver_type=SecondaryApproverType.EMAIL, approver_value="manager@example.com"
                ),
                urgency_overrides={
                    UrgencyLevel.CRITICAL: UrgencyTimingProfile(
                        reminder_minutes=10,  # INVALID: reminder after escalation
                        escalation_minutes=5,
                        expiry_minutes=15,
                    )
                },
            )

        # Verify the error message mentions the constraint
        error_message = str(exc_info.value)
        assert "after reminder" in error_message.lower() or "escalation" in error_message.lower()

    def test_invalid_escalation_policy_escalation_after_expiry(self):
        """Escalation policy with escalation >= expiry should fail at Pydantic validation."""
        from pydantic import ValidationError

        # Pydantic validates this at model instantiation time
        with pytest.raises(ValidationError) as exc_info:
            EscalationPolicy(
                secondary_approver=SecondaryApprover(
                    approver_type=SecondaryApproverType.EMAIL, approver_value="manager@example.com"
                ),
                urgency_overrides={
                    UrgencyLevel.STANDARD: UrgencyTimingProfile(
                        reminder_minutes=30,
                        escalation_minutes=120,  # INVALID: escalation after expiry
                        expiry_minutes=60,
                    )
                },
            )

        # Verify the error message mentions the constraint
        error_message = str(exc_info.value)
        assert "after escalation" in error_message.lower() or "expiry" in error_message.lower()

    # ============================================================
    # CompanySettings create validation tests
    # ============================================================

    def test_validate_create_valid_company_settings(self):
        """Valid CompanySettings should pass creation validation."""
        settings = CompanySettings(
            company_id="acme-corp",
            default_timezone="America/New_York",
            default_channels=["email", "slack"],
            default_escalation_policy=None,  # Optional
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        result = CompanySettingsValidator.validate_create(settings)
        assert result.valid
        assert len(result.errors) == 0

    def test_validate_create_invalid_company_settings_multiple_errors(self):
        """Invalid CompanySettings should fail with multiple errors."""
        settings = CompanySettings(
            company_id="INVALID_COMPANY",  # Invalid: uppercase
            default_timezone="Invalid/Zone",  # Invalid timezone
            default_channels=["invalid-channel"],  # Invalid channel
            default_escalation_policy=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        result = CompanySettingsValidator.validate_create(settings)
        assert not result.valid
        assert len(result.errors) == 3  # company_id, timezone, channel

    # ============================================================
    # CompanySettings update validation tests
    # ============================================================

    def test_validate_update_immutability_violation(self):
        """Updating company_id should fail (immutability)."""
        existing = CompanySettings(
            company_id="acme-corp",
            default_timezone="UTC",
            default_channels=["email"],
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = CompanySettings(
            company_id="different-corp",  # INVALID: cannot change
            default_timezone="America/New_York",
            default_channels=["email"],
            created_at=existing.created_at,
            updated_at=now_iso(),
        )
        result = CompanySettingsValidator.validate_update(updated, existing)
        assert not result.valid
        assert len(result.errors) >= 1
        assert result.errors[0].field == "company_id"
        assert "Cannot change company_id" in result.errors[0].error

    def test_validate_update_partial_valid(self):
        """Partial update with valid changes should pass."""
        existing = CompanySettings(
            company_id="acme-corp",
            default_timezone="UTC",
            default_channels=["email"],
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = CompanySettings(
            company_id="acme-corp",  # Same - valid
            default_timezone="Europe/Rome",  # Changed - valid
            default_channels=["email"],
            created_at=existing.created_at,
            updated_at=now_iso(),
        )
        result = CompanySettingsValidator.validate_update(updated, existing)
        assert result.valid
        assert len(result.errors) == 0


class TestProjectSettingsValidator:
    """Tests for ProjectSettingsValidator."""

    # ============================================================
    # project_id validation tests
    # ============================================================

    def test_valid_project_id(self):
        """Valid project_id formats should pass."""
        result = ValidationResult(valid=True)
        ProjectSettingsValidator.validate_project_id("my-project_123", result)
        assert result.valid
        assert len(result.errors) == 0

    def test_invalid_project_id_uppercase(self):
        """project_id with uppercase should fail."""
        result = ValidationResult(valid=True)
        ProjectSettingsValidator.validate_project_id("My-Project", result)
        assert not result.valid
        assert "lowercase" in result.errors[0].error

    def test_invalid_project_id_too_short(self):
        """project_id shorter than 3 chars should fail."""
        result = ValidationResult(valid=True)
        ProjectSettingsValidator.validate_project_id("ab", result)
        assert not result.valid

    # ============================================================
    # company_id reference integrity tests
    # ============================================================

    def test_company_id_exists_check_pass(self):
        """company_id validation with existence check should pass if company exists."""
        result = ValidationResult(valid=True)

        def company_exists(cid):
            return True  # Mock: company exists

        ProjectSettingsValidator.validate_company_id_exists("acme-corp", result, company_exists)
        assert result.valid
        assert len(result.errors) == 0

    def test_company_id_exists_check_fail(self):
        """company_id validation should fail if company doesn't exist."""
        result = ValidationResult(valid=True)

        def company_exists(cid):
            return False  # Mock: company doesn't exist

        ProjectSettingsValidator.validate_company_id_exists("non-existent-company", result, company_exists)
        assert not result.valid
        assert len(result.errors) == 1
        assert "Company not found" in result.errors[0].error

    def test_company_id_format_validation_before_existence_check(self):
        """Invalid company_id format should fail even without existence check."""
        result = ValidationResult(valid=True)
        ProjectSettingsValidator.validate_company_id_exists("INVALID_FORMAT", result, None)
        assert not result.valid
        assert "Invalid company_id format" in result.errors[0].error

    # ============================================================
    # ProjectSettings create validation tests
    # ============================================================

    def test_validate_create_valid_project_settings(self):
        """Valid ProjectSettings should pass creation validation."""
        settings = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=["email", "slack"],
            escalation_policy=None,
            timezone="America/Los_Angeles",
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return True

        result = ProjectSettingsValidator.validate_create(settings, company_exists)
        assert result.valid
        assert len(result.errors) == 0

    def test_validate_create_null_overrides_allowed(self):
        """ProjectSettings with null overrides should pass (inherits company defaults)."""
        settings = ProjectSettings(
            project_id="minimal-project",
            company_id="acme-corp",
            notification_channels=None,  # Allowed - inherits company
            escalation_policy=None,  # Allowed - inherits company
            timezone=None,  # Allowed - inherits company
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return True

        result = ProjectSettingsValidator.validate_create(settings, company_exists)
        assert result.valid
        assert len(result.errors) == 0

    def test_validate_create_empty_array_allowed(self):
        """ProjectSettings with empty notification_channels should pass (disables notifications)."""
        settings = ProjectSettings(
            project_id="quiet-project",
            company_id="acme-corp",
            notification_channels=[],  # Explicitly allowed
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return True

        result = ProjectSettingsValidator.validate_create(settings, company_exists)
        assert result.valid
        assert len(result.errors) == 0

    def test_validate_create_company_not_found(self):
        """ProjectSettings with non-existent company_id should fail."""
        settings = ProjectSettings(
            project_id="orphan-project",
            company_id="non-existent-company",
            notification_channels=None,
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return False  # Company doesn't exist

        result = ProjectSettingsValidator.validate_create(settings, company_exists)
        assert not result.valid
        assert len(result.errors) == 1
        assert "Company not found" in result.errors[0].error

    # ============================================================
    # ProjectSettings update validation tests
    # ============================================================

    def test_validate_update_immutability_project_id(self):
        """Updating project_id should fail (immutability)."""
        existing = ProjectSettings(
            project_id="original-project",
            company_id="acme-corp",
            notification_channels=None,
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = ProjectSettings(
            project_id="different-project",  # INVALID: cannot change
            company_id="acme-corp",
            notification_channels=None,
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        result = ProjectSettingsValidator.validate_update(updated, existing)
        assert not result.valid
        assert "Cannot change project_id" in result.errors[0].error

    def test_validate_update_immutability_company_id(self):
        """Updating company_id should fail (immutability)."""
        existing = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=None,
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = ProjectSettings(
            project_id="my-project",
            company_id="different-corp",  # INVALID: cannot change
            notification_channels=None,
            escalation_policy=None,
            timezone=None,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        result = ProjectSettingsValidator.validate_update(updated, existing)
        assert not result.valid
        assert "Cannot change company_id" in result.errors[0].error

    def test_validate_update_partial_valid(self):
        """Partial update with valid changes should pass."""
        existing = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=["email"],
            escalation_policy=None,
            timezone="UTC",
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=["email", "slack"],  # Changed - valid
            escalation_policy=None,
            timezone="America/New_York",  # Changed - valid
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return True

        result = ProjectSettingsValidator.validate_update(updated, existing, company_exists)
        assert result.valid
        assert len(result.errors) == 0

    def test_validate_update_invalid_timezone_change(self):
        """Partial update with invalid timezone should fail."""
        existing = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=None,
            escalation_policy=None,
            timezone="UTC",
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        updated = ProjectSettings(
            project_id="my-project",
            company_id="acme-corp",
            notification_channels=None,
            escalation_policy=None,
            timezone="Invalid/Zone",  # Invalid timezone
            created_at=now_iso(),
            updated_at=now_iso(),
        )

        def company_exists(cid):
            return True

        result = ProjectSettingsValidator.validate_update(updated, existing, company_exists)
        assert not result.valid
        assert "Invalid timezone" in result.errors[0].error


class TestValidationResult:
    """Tests for ValidationResult helper class."""

    def test_add_error_marks_invalid(self):
        """Adding error should mark result as invalid."""
        result = ValidationResult(valid=True)
        assert result.valid

        result.add_error("field", "error message")

        assert not result.valid
        assert len(result.errors) == 1
        assert result.errors[0].field == "field"
        assert result.errors[0].error == "error message"

    def test_has_errors(self):
        """has_errors should correctly detect errors."""
        result = ValidationResult(valid=True)
        assert not result.has_errors()

        result.add_error("field", "error")
        assert result.has_errors()

    def test_multiple_errors(self):
        """Multiple errors should accumulate."""
        result = ValidationResult(valid=True)

        result.add_error("field1", "error1")
        result.add_error("field2", "error2")
        result.add_error("field3", "error3")

        assert not result.valid
        assert len(result.errors) == 3
        assert result.errors[0].field == "field1"
        assert result.errors[1].field == "field2"
        assert result.errors[2].field == "field3"
