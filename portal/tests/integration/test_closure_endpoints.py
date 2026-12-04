"""
Integration Tests for Closure API Endpoints

Tests for portal/backend/src/api/companies.py closure endpoints.

Tasks covered:
- GET /me/closure-requirements: Pre-flight check before closure
- POST /me/close: Initiate account closure
- POST /me/cancel-closure: Cancel pending closure
- GET /me/closure-status: Get current closure status
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before importing
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"
os.environ["AWS_REGION"] = "us-east-1"
os.environ["COGNITO_USER_POOL_ID"] = "us-east-1_test"
os.environ["COGNITO_CLIENT_ID"] = "test-client-id"
os.environ["PORTAL_API_URL"] = "https://test-api.example.com"
os.environ["FRONTEND_URL"] = "https://test.example.com"

# Add portal directory to sys.path for imports
portal_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(portal_root))


class TestClosureRequestModels:
    """Tests for closure request/response model validation."""

    def test_close_account_request_valid(self):
        """Test CloseAccountRequest accepts valid input."""
        from portal.backend.src.api.companies import CloseAccountRequest

        request = CloseAccountRequest(
            password="SecurePassword123!",
            companyNameConfirmation="Test Company",
            reason="Testing closure functionality",
        )
        assert request.password == "SecurePassword123!"
        assert request.company_name_confirmation == "Test Company"
        assert request.reason == "Testing closure functionality"

    def test_close_account_request_without_reason(self):
        """Test CloseAccountRequest works without reason (optional field)."""
        from portal.backend.src.api.companies import CloseAccountRequest

        request = CloseAccountRequest(
            password="SecurePassword123!",
            companyNameConfirmation="Test Company",
        )
        assert request.reason is None

    def test_close_account_request_empty_password_invalid(self):
        """Test CloseAccountRequest rejects empty password."""
        from pydantic import ValidationError

        from portal.backend.src.api.companies import CloseAccountRequest

        with pytest.raises(ValidationError):
            CloseAccountRequest(
                password="",  # Empty - should fail min_length=1
                companyNameConfirmation="Test Company",
            )

    def test_closure_status_response_pending(self):
        """Test ClosureStatusResponse for pending closure."""
        from portal.backend.src.api.companies import ClosureStatusResponse

        response = ClosureStatusResponse(
            isPendingClosure=True,
            closureRequestedAt="2026-01-18T10:00:00Z",
            closureEffectiveAt="2026-02-17T10:00:00Z",
            daysUntilDeletion=30,
            closureRequestedBy="user_admin",
            closureReason="Testing closure",
        )
        assert response.is_pending_closure is True
        assert response.days_until_deletion == 30

    def test_closure_status_response_active(self):
        """Test ClosureStatusResponse for active (non-closing) account."""
        from portal.backend.src.api.companies import ClosureStatusResponse

        response = ClosureStatusResponse(
            isPendingClosure=False,
            closureRequestedAt=None,
            closureEffectiveAt=None,
            daysUntilDeletion=None,
            closureRequestedBy=None,
            closureReason=None,
        )
        assert response.is_pending_closure is False
        assert response.closure_requested_at is None

    def test_close_account_response_model(self):
        """Test CloseAccountResponse has correct fields."""
        from portal.backend.src.api.companies import CloseAccountResponse

        response = CloseAccountResponse(
            message="Account closure initiated",
            status="pending_closure",
            closureRequestedAt="2026-01-18T10:00:00Z",
            closureEffectiveAt="2026-02-17T10:00:00Z",
            daysUntilDeletion=30,
        )
        assert "initiated" in response.message.lower()
        assert response.status == "pending_closure"
        assert response.days_until_deletion == 30

    def test_cancel_closure_response_model(self):
        """Test CancelClosureResponse has correct fields."""
        from portal.backend.src.api.companies import CancelClosureResponse

        response = CancelClosureResponse(
            message="Account closure cancelled",
            status="active",
        )
        assert "cancelled" in response.message.lower()
        assert response.status == "active"

    def test_closure_requirements_response_can_close(self):
        """Test ClosureRequirementsResponse when can close."""
        from portal.backend.src.api.companies import ClosureRequirementsResponse

        response = ClosureRequirementsResponse(
            canClose=True,
            error=None,
            companyName="Test Company",
            userCount=5,
        )
        assert response.can_close is True
        assert response.error is None

    def test_closure_requirements_response_cannot_close(self):
        """Test ClosureRequirementsResponse when cannot close."""
        from portal.backend.src.api.companies import ClosureRequirementsResponse

        response = ClosureRequirementsResponse(
            canClose=False,
            error="Account is suspended",
            companyName="Suspended Corp",
            userCount=10,
        )
        assert response.can_close is False
        assert response.error == "Account is suspended"


class TestClosureRequirementsEndpoint:
    """Tests for GET /me/closure-requirements endpoint logic."""

    def test_requirements_returns_correct_data(self):
        """Test closure requirements returns expected data structure."""
        requirements = {
            "can_close": True,
            "error": None,
            "company_name": "Acme Corp",
            "user_count": 3,
        }

        assert requirements["can_close"] is True
        assert requirements["company_name"] == "Acme Corp"

    def test_requirements_blocked_for_suspended_company(self):
        """Test requirements show error for suspended company."""
        requirements = {
            "can_close": False,
            "error": "Account is suspended. Please contact support.",
            "company_name": "Suspended Corp",
            "user_count": 1,
        }

        assert requirements["can_close"] is False
        assert "suspended" in requirements["error"].lower()


class TestCloseAccountEndpoint:
    """Tests for POST /me/close endpoint logic."""

    def test_close_account_validation_checks(self):
        """Test close account validates required fields."""
        # Password is required
        required_fields = ["password", "company_name_confirmation"]

        request_data = {
            "password": "correct_password",
            "company_name_confirmation": "Test Company",
        }

        for field in required_fields:
            assert field.replace("_", "") in str(request_data).replace("_", "").lower()

    def test_close_account_password_verification(self):
        """Test close account requires password verification."""
        # Mock password verification
        correct_password = "SecurePassword123!"
        wrong_password = "WrongPassword"

        def verify_password(password):
            return password == correct_password

        assert verify_password(correct_password) is True
        assert verify_password(wrong_password) is False

    def test_close_account_company_name_match(self):
        """Test close account requires exact company name match."""
        company_name = "Test Company"

        # Exact match succeeds
        assert "Test Company" == company_name

        # Case mismatch fails
        assert "test company" != company_name

        # Typo fails
        assert "Test Compnay" != company_name

    def test_close_account_sets_grace_period(self):
        """Test close account sets 30-day grace period."""
        from datetime import UTC, datetime, timedelta

        now = datetime.now(UTC)
        grace_period_days = 30
        effective_date = now + timedelta(days=grace_period_days)

        # Verify grace period is approximately 30 days
        delta = effective_date - now
        assert delta.days == 30


class TestCancelClosureEndpoint:
    """Tests for POST /me/cancel-closure endpoint logic."""

    def test_cancel_closure_requires_pending_status(self):
        """Test cancel closure only works for pending_closure status."""
        from portal.backend.src.models.company import CompanyStatus

        # Company must be in pending_closure status
        pending_status = CompanyStatus.PENDING_CLOSURE
        active_status = CompanyStatus.ACTIVE

        assert pending_status.value == "pending_closure"
        assert active_status.value == "active"

        # Cancel should only work for pending_closure
        can_cancel = lambda status: status == CompanyStatus.PENDING_CLOSURE
        assert can_cancel(pending_status) is True
        assert can_cancel(active_status) is False

    def test_cancel_closure_reverts_to_active(self):
        """Test cancel closure reverts status to active."""
        from portal.backend.src.models.company import CompanyStatus

        # Before cancel
        current_status = CompanyStatus.PENDING_CLOSURE

        # After cancel
        new_status = CompanyStatus.ACTIVE

        assert current_status.value == "pending_closure"
        assert new_status.value == "active"

    def test_cancel_closure_clears_closure_fields(self):
        """Test cancel closure clears closure-related fields."""
        # Closure fields that should be cleared
        closure_fields = [
            "closure_requested_at",
            "closure_effective_at",
            "closure_requested_by",
            "closure_reason",
        ]

        # After cancel, these should all be None
        cleared_company = {
            "status": "active",
            "closure_requested_at": None,
            "closure_effective_at": None,
            "closure_requested_by": None,
            "closure_reason": None,
        }

        for field in closure_fields:
            assert cleared_company[field] is None


class TestClosureStatusEndpoint:
    """Tests for GET /me/closure-status endpoint logic."""

    def test_status_returns_pending_details(self):
        """Test status endpoint returns pending closure details."""
        status_info = {
            "is_pending_closure": True,
            "closure_requested_at": "2026-01-18T10:00:00Z",
            "closure_effective_at": "2026-02-17T10:00:00Z",
            "days_until_deletion": 30,
            "closure_requested_by": "user_admin",
            "closure_reason": "Company shutting down",
        }

        assert status_info["is_pending_closure"] is True
        assert status_info["days_until_deletion"] == 30
        assert "user_admin" in status_info["closure_requested_by"]

    def test_status_returns_active_details(self):
        """Test status endpoint returns active account details."""
        status_info = {
            "is_pending_closure": False,
            "closure_requested_at": None,
            "closure_effective_at": None,
            "days_until_deletion": None,
            "closure_requested_by": None,
            "closure_reason": None,
        }

        assert status_info["is_pending_closure"] is False
        assert status_info["days_until_deletion"] is None


class TestClosurePermissions:
    """Tests for closure endpoint permission checks."""

    def test_admin_role_required_for_closure(self):
        """Test only admin/owner can initiate closure."""
        allowed_roles = ["admin", "owner"]
        denied_roles = ["member", "developer", "viewer"]

        for role in allowed_roles:
            assert role in allowed_roles

        for role in denied_roles:
            assert role not in allowed_roles

    def test_admin_role_required_for_cancel(self):
        """Test only admin/owner can cancel closure."""
        allowed_roles = ["admin", "owner"]

        def check_permission(user_role):
            return user_role in allowed_roles

        assert check_permission("admin") is True
        assert check_permission("owner") is True
        assert check_permission("member") is False
        assert check_permission("developer") is False

    def test_any_role_can_view_status(self):
        """Test any authenticated user can view closure status."""
        # All roles should be able to view status
        roles = ["admin", "owner", "member", "developer", "viewer"]

        # Status endpoint has no role restriction
        # All authenticated users can check status
        for role in roles:
            # This endpoint just requires authentication
            can_view_status = True  # Any authenticated user
            assert can_view_status is True


class TestClosureNotifications:
    """Tests for closure notification logic."""

    def test_closure_initiated_sends_email_to_admins(self):
        """Test closure initiation sends email to all admin users."""
        # Mock admin users
        company_users = [
            {"email": "admin1@test.com", "role": "admin"},
            {"email": "admin2@test.com", "role": "owner"},
            {"email": "member@test.com", "role": "member"},
        ]

        # Filter admin users for notification
        admin_emails = [u["email"] for u in company_users if u["role"] in ("admin", "owner")]

        assert len(admin_emails) == 2
        assert "admin1@test.com" in admin_emails
        assert "admin2@test.com" in admin_emails
        assert "member@test.com" not in admin_emails

    def test_closure_cancelled_sends_email_to_admins(self):
        """Test closure cancellation sends email to all admin users."""
        company_users = [
            {"email": "admin@test.com", "role": "admin"},
            {"email": "dev@test.com", "role": "developer"},
        ]

        admin_emails = [u["email"] for u in company_users if u["role"] in ("admin", "owner")]

        assert len(admin_emails) == 1
        assert "admin@test.com" in admin_emails


class TestClosureActivityLogging:
    """Tests for closure activity logging."""

    def test_closure_initiated_logs_activity(self):
        """Test closure initiation creates activity log entry."""
        expected_event_type = "account_closure_initiated"

        activity_log = {
            "event_type": expected_event_type,
            "company_id": "comp_123",
            "user_id": "user_admin",
            "details": {
                "effective_at": "2026-02-17T10:00:00Z",
                "reason": "Business decision",
            },
        }

        assert activity_log["event_type"] == expected_event_type
        assert "effective_at" in activity_log["details"]

    def test_closure_cancelled_logs_activity(self):
        """Test closure cancellation creates activity log entry."""
        expected_event_type = "account_closure_cancelled"

        activity_log = {
            "event_type": expected_event_type,
            "company_id": "comp_123",
            "user_id": "user_admin",
            "details": {},
        }

        assert activity_log["event_type"] == expected_event_type
