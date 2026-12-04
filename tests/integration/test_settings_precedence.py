"""
Integration Test for Settings Precedence

Test Project > Company > System defaults precedence.

Scenario (from spec):
Admin creates CompanySettings with default Slack channel
→ Project overrides with Email
→ Notification uses Email for that project

Tests:
- Company-level defaults applied when no project settings
- Project-level overrides take precedence over company
- System defaults used when no company/project settings
- Escalation policy precedence resolution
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
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.config_service import ConfigService


class TestSettingsPrecedence:
    """Integration test for settings precedence."""

    @pytest.fixture
    def company_repo(self):
        """Create CompanySettingsRepository."""
        return CompanySettingsRepository()

    @pytest.fixture
    def project_repo(self):
        """Create ProjectSettingsRepository."""
        return ProjectSettingsRepository()

    @pytest.fixture
    def config_service(self, company_repo, project_repo):
        """Create ConfigService."""
        return ConfigService(company_repo, project_repo)

    @pytest.fixture
    def sample_company_settings(self, company_repo):
        """Create and persist company settings with Slack default."""
        settings = CompanySettings(
            companyId="test-company-001",
            defaultChannels=["slack", "email"],  # Company default: Slack + Email
            defaultTimezone="America/New_York",
            createdAt=datetime.now(UTC).isoformat(),
            updatedAt=datetime.now(UTC).isoformat(),
            defaultEscalationPolicy=EscalationPolicy(
                secondaryApprover=SecondaryApprover(
                    approverType=SecondaryApproverType.EMAIL, approverValue="admin@company.com"
                ),
                urgencyOverrides={
                    UrgencyLevel.CRITICAL: UrgencyTimingProfile(reminderMinutes=1, escalationMinutes=3, expiryMinutes=5)
                },
            ),
        )

        # Store in DynamoDB
        company_repo.create(settings)
        return settings

    @pytest.fixture
    def sample_project_settings(self, project_repo):
        """Create and persist project settings with Email override."""
        settings = ProjectSettings(
            projectId="test-project-001",
            companyId="test-company-001",
            notificationChannels=["email"],  # Project override: Email ONLY
            timezone="Europe/Rome",  # Override timezone
            escalationPolicy=EscalationPolicy(
                secondaryApprover=SecondaryApprover(
                    approverType=SecondaryApproverType.SLACK_CHANNEL, approverValue="C1234567890"
                )
            ),
            createdAt=datetime.now(UTC).isoformat(),
            updatedAt=datetime.now(UTC).isoformat(),
        )

        # Store in DynamoDB
        project_repo.create(settings)
        return settings

    def test_company_defaults_no_project(self, config_service, sample_company_settings):
        """
        Test company defaults used when no project settings exist.

        Scenario:
        1. Company has default channels: ["slack", "email"]
        2. No project settings
        3. Verify company defaults used
        """
        # Resolve settings for project without project settings
        resolved = config_service.resolve_settings(project_id="non-existent-project", company_id="test-company-001")

        # Verify company defaults used
        assert resolved["channels"] == ["slack", "email"]
        assert resolved["timezone"] == "America/New_York"
        assert resolved["escalation_policy"] is not None
        assert resolved["escalation_policy"].secondary_approver.approver_value == "admin@company.com"

    def test_project_overrides_company(self, config_service, sample_company_settings, sample_project_settings):
        """
        Test project overrides take precedence over company defaults (PRIMARY SCENARIO).

        Scenario:
        1. Company default: ["slack", "email"]
        2. Project override: ["email"]
        3. Verify project override used
        """
        # Resolve settings for project with overrides
        resolved = config_service.resolve_settings(project_id="test-project-001", company_id="test-company-001")

        # Verify project overrides used
        assert resolved["channels"] == ["email"]  # Project override
        assert resolved["timezone"] == "Europe/Rome"  # Project override
        assert resolved["escalation_policy"].secondary_approver.approver_value == "C1234567890"  # Project override

    def test_system_defaults_no_company(self, config_service):
        """
        Test system defaults used when no company settings exist.

        Scenario:
        1. No company settings
        2. No project settings
        3. Verify system defaults used
        """
        # Resolve settings for non-existent company
        resolved = config_service.resolve_settings(project_id="proj_456", company_id="non-existent-company")

        # Verify system defaults used
        assert resolved["channels"] == ["email"]  # System default
        assert resolved["timezone"] == "UTC"  # System default
        assert resolved["language"] == "en-US"  # System default
        assert resolved["escalation_policy"] is None

    def test_escalation_policy_precedence(self, config_service, sample_company_settings, sample_project_settings):
        """
        Test escalation policy precedence:
        Request > Project > Company > System.
        """
        # Test 1: Request-level fallback (highest precedence)
        policy = config_service.resolve_escalation_policy(
            project_id="test-project-001",
            company_id="test-company-001",
            request_level_fallback="email:urgent@company.com",
        )
        assert policy.secondary_approver.approver_value == "urgent@company.com"

        # Test 2: Project-level (no request fallback)
        policy = config_service.resolve_escalation_policy(
            project_id="test-project-001", company_id="test-company-001", request_level_fallback=None
        )
        assert policy.secondary_approver.approver_value == "C1234567890"

        # Test 3: Company-level (no project settings)
        policy = config_service.resolve_escalation_policy(
            project_id="non-existent-project", company_id="test-company-001", request_level_fallback=None
        )
        assert policy.secondary_approver.approver_value == "admin@company.com"

    def test_urgency_timing_override_precedence(self, config_service, sample_company_settings):
        """
        Test urgency timing override precedence.

        Company has custom critical timing: 1min/3min/5min
        Verify override used instead of system default (2min/5min/10min)
        """
        # Resolve timing for critical urgency
        timing = config_service.resolve_urgency_timing(
            urgency="critical", project_id="test-project-001", company_id="test-company-001"
        )

        # Verify company override used (not system default)
        assert timing.reminder_minutes == 1  # Company override
        assert timing.escalation_minutes == 3  # Company override
        assert timing.expiry_minutes == 5  # Company override

    def test_notification_channel_resolution(self, config_service, sample_company_settings, sample_project_settings):
        """
        Test get_channels method respects precedence.

        Scenario:
        1. Company default: ["slack", "email"]
        2. Project override: ["email"]
        3. Verify Email used for project notifications
        """
        # Get channels for project with override
        channels = config_service.get_channels(project_id="test-project-001", company_id="test-company-001")

        # Verify project override used
        assert channels == ["email"]
        assert "slack" not in channels  # Slack excluded by project override

        # Get channels for project without override
        channels_no_override = config_service.get_channels(project_id="other-project", company_id="test-company-001")

        # Verify company default used
        assert channels_no_override == ["slack", "email"]

    def test_partial_project_override(self, config_service, project_repo, sample_company_settings):
        """
        Test partial project override (only channels, not timezone).

        Scenario:
        1. Project overrides channels but not timezone
        2. Verify channels from project, timezone from company
        """
        # Create project with only channel override
        partial_project = ProjectSettings(
            projectId="partial-project",
            companyId="test-company-001",
            notificationChannels=["email"],  # Override channels
            # No timezone override
            createdAt=datetime.now(UTC).isoformat(),
            updatedAt=datetime.now(UTC).isoformat(),
        )
        project_repo.create(partial_project)

        # Resolve settings
        resolved = config_service.resolve_settings(project_id="partial-project", company_id="test-company-001")

        # Verify partial override
        assert resolved["channels"] == ["email"]  # Project override
        assert resolved["timezone"] == "America/New_York"  # Company default (not overridden)
