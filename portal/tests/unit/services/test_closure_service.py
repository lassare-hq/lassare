"""
Unit Tests for Closure Service

Tests for portal/backend/src/services/closure_service.py

Tests covered:
- validate_closure_requirements: Valid company, invalid company, not found
- initiate_closure: Valid closure, invalid password, wrong company name, not admin
- cancel_closure: Valid cancellation, not pending closure, not admin
- get_closure_status: Pending closure, not pending, not found
- process_pending_closures: Process expired closures
"""

import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before any portal imports
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"
os.environ["AWS_REGION"] = "us-east-1"
os.environ["COGNITO_USER_POOL_ID"] = "us-east-1_test"
os.environ["COGNITO_CLIENT_ID"] = "test-client-id"
os.environ["PORTAL_API_URL"] = "https://test-api.example.com"
os.environ["FRONTEND_URL"] = "https://test.example.com"

# Add portal directory to sys.path for imports
portal_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(portal_root))

# Import models (these don't trigger closure_service imports)
from portal.backend.src.models.company import CompanyStatus

# Import the closure_service module to make it available for patching
# This must happen AFTER env vars are set and path is configured
import portal.backend.src.services.closure_service as closure_service_module


def create_mock_company(
    company_id="comp_123",
    company_name="Test Company",
    status="active",
    can_close=True,
    is_pending=False,
    days_until_deletion=None,
    owner_user_id="user_admin",
):
    """Create a mock company object."""
    company = MagicMock()
    company.company_id = company_id
    company.company_name = company_name
    company.owner_user_id = owner_user_id
    company.closure_requested_at = datetime.now(UTC).isoformat() if is_pending else None
    company.closure_effective_at = (
        (datetime.now(UTC) + timedelta(days=days_until_deletion or 15)).isoformat()
        if is_pending
        else None
    )
    company.closure_requested_by = "user_admin" if is_pending else None
    company.closure_reason = "Testing" if is_pending else None

    # Mock status
    status_mock = MagicMock()
    status_mock.value = status
    company.status = status_mock

    if can_close and not is_pending:
        company.can_initiate_closure.return_value = (True, None)
    else:
        company.can_initiate_closure.return_value = (
            False,
            "Account is already pending closure" if is_pending else "Cannot close",
        )

    company.is_pending_closure.return_value = is_pending
    company.get_days_until_deletion.return_value = days_until_deletion

    return company


def create_mock_user(user_id="user_admin", email="admin@test.com", role="admin", company_id="comp_123"):
    """Create a mock user object."""
    user = MagicMock()
    user.user_id = user_id
    user.email = email
    user.role = role
    user.company_id = company_id
    return user


class TestValidateClosureRequirements:
    """Tests for validate_closure_requirements method."""

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_valid_company_can_close(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that an active company can initiate closure."""
        mock_company = create_mock_company()
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.list_by_company.return_value = [MagicMock(), MagicMock()]

        service = closure_service_module.ClosureService()
        result = service.validate_closure_requirements("comp_123")

        assert result["can_close"] is True
        assert result["error"] is None
        assert result["company_name"] == "Test Company"
        assert result["user_count"] == 2

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_pending_closure_cannot_close_again(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that a company pending closure cannot initiate again."""
        mock_company = create_mock_company(
            company_id="comp_pending",
            status="pending_closure",
            is_pending=True,
            can_close=False,
        )
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.list_by_company.return_value = []

        service = closure_service_module.ClosureService()
        result = service.validate_closure_requirements("comp_pending")

        assert result["can_close"] is False
        assert "already pending" in result["error"]

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_company_not_found_raises_error(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that NotFoundError is raised for non-existent company."""
        from portal.backend.src.utils.exceptions import NotFoundError

        mock_company_repo_cls.return_value.get.return_value = None

        service = closure_service_module.ClosureService()

        with pytest.raises(NotFoundError) as exc_info:
            service.validate_closure_requirements("comp_nonexistent")

        assert "Company not found" in str(exc_info.value)


class TestInitiateClosure:
    """Tests for initiate_closure method."""

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_initiate_closure_success(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test successful closure initiation."""
        mock_company = create_mock_company()
        mock_user = create_mock_user()
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user
        mock_company_repo_cls.return_value.initiate_closure.return_value = mock_company

        service = closure_service_module.ClosureService()
        service.verify_password = MagicMock(return_value=True)

        result = service.initiate_closure(
            company_id="comp_123",
            admin_user_id="user_admin",
            cognito_user_id="cognito_123",
            password="correct_password",
            company_name_confirmation="Test Company",
            reason="Testing closure",
        )

        assert result == mock_company
        mock_company_repo_cls.return_value.initiate_closure.assert_called_once()

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_initiate_closure_wrong_password(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that wrong password rejects closure."""
        from portal.backend.src.utils.exceptions import ValidationError

        mock_company = create_mock_company()
        mock_user = create_mock_user()
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()
        service.verify_password = MagicMock(return_value=False)

        with pytest.raises(ValidationError) as exc_info:
            service.initiate_closure(
                company_id="comp_123",
                admin_user_id="user_admin",
                cognito_user_id="cognito_123",
                password="wrong_password",
                company_name_confirmation="Test Company",
            )

        assert "Incorrect password" in str(exc_info.value)

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_initiate_closure_wrong_company_name(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that wrong company name rejects closure."""
        from portal.backend.src.utils.exceptions import ValidationError

        mock_company = create_mock_company()
        mock_user = create_mock_user()
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()
        service.verify_password = MagicMock(return_value=True)

        with pytest.raises(ValidationError) as exc_info:
            service.initiate_closure(
                company_id="comp_123",
                admin_user_id="user_admin",
                cognito_user_id="cognito_123",
                password="correct_password",
                company_name_confirmation="Wrong Company Name",
            )

        assert "Company name does not match" in str(exc_info.value)

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_initiate_closure_not_owner(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that non-owner cannot initiate closure."""
        from portal.backend.src.utils.exceptions import AuthorizationError

        # Company owner is user_admin, but we're passing user_member
        mock_company = create_mock_company(owner_user_id="user_admin")
        mock_user = create_mock_user(user_id="user_member", role="member")
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()

        with pytest.raises(AuthorizationError) as exc_info:
            service.initiate_closure(
                company_id="comp_123",
                admin_user_id="user_member",
                cognito_user_id="cognito_member",
                password="password",
                company_name_confirmation="Test Company",
            )

        assert "Only the company owner" in str(exc_info.value)

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_initiate_closure_already_pending(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that already pending closure cannot be initiated again."""
        from portal.backend.src.utils.exceptions import ValidationError

        mock_company = create_mock_company(
            company_id="comp_pending",
            status="pending_closure",
            is_pending=True,
            can_close=False,
            owner_user_id="user_admin",
        )
        mock_user = create_mock_user(company_id="comp_pending")
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()

        with pytest.raises(ValidationError) as exc_info:
            service.initiate_closure(
                company_id="comp_pending",
                admin_user_id="user_admin",
                cognito_user_id="cognito_123",
                password="password",
                company_name_confirmation="Test Company",
            )

        assert "already pending closure" in str(exc_info.value).lower()


class TestCancelClosure:
    """Tests for cancel_closure method."""

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_cancel_closure_success(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test successful closure cancellation."""
        mock_company = create_mock_company(
            company_id="comp_pending",
            is_pending=True,
        )
        # Set status to CompanyStatus.PENDING_CLOSURE for comparison
        mock_company.status = CompanyStatus.PENDING_CLOSURE
        mock_user = create_mock_user(company_id="comp_pending")
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user
        mock_company_repo_cls.return_value.cancel_closure.return_value = mock_company

        service = closure_service_module.ClosureService()
        result = service.cancel_closure(
            company_id="comp_pending",
            admin_user_id="user_admin",
        )

        assert result == mock_company
        mock_company_repo_cls.return_value.cancel_closure.assert_called_once_with("comp_pending")

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_cancel_closure_not_pending(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that cancelling non-pending closure fails."""
        from portal.backend.src.utils.exceptions import ValidationError

        mock_company = create_mock_company()
        mock_company.status = CompanyStatus.ACTIVE
        mock_user = create_mock_user()
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()

        with pytest.raises(ValidationError) as exc_info:
            service.cancel_closure(
                company_id="comp_123",
                admin_user_id="user_admin",
            )

        assert "not pending closure" in str(exc_info.value)

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_cancel_closure_not_owner(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that non-owner cannot cancel closure."""
        from portal.backend.src.utils.exceptions import AuthorizationError

        mock_company = create_mock_company(
            company_id="comp_pending",
            is_pending=True,
            owner_user_id="user_admin",
        )
        mock_company.status = CompanyStatus.PENDING_CLOSURE
        mock_user = create_mock_user(user_id="user_member", role="member", company_id="comp_pending")
        mock_company_repo_cls.return_value.get.return_value = mock_company
        mock_user_repo_cls.return_value.get.return_value = mock_user

        service = closure_service_module.ClosureService()

        with pytest.raises(AuthorizationError) as exc_info:
            service.cancel_closure(
                company_id="comp_pending",
                admin_user_id="user_member",
            )

        assert "Only the company owner" in str(exc_info.value)


class TestGetClosureStatus:
    """Tests for get_closure_status method."""

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_get_status_pending_closure(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test getting status for company with pending closure."""
        mock_company = create_mock_company(
            company_id="comp_pending",
            is_pending=True,
            days_until_deletion=15,
        )
        mock_company.status = CompanyStatus.PENDING_CLOSURE
        mock_company_repo_cls.return_value.get.return_value = mock_company

        service = closure_service_module.ClosureService()
        result = service.get_closure_status("comp_pending")

        assert result["is_pending_closure"] is True
        assert result["days_until_deletion"] == 15
        assert result["closure_requested_by"] == "user_admin"

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_get_status_active_company(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test getting status for active company."""
        mock_company = create_mock_company()
        mock_company_repo_cls.return_value.get.return_value = mock_company

        service = closure_service_module.ClosureService()
        result = service.get_closure_status("comp_123")

        assert result["is_pending_closure"] is False
        assert result["days_until_deletion"] is None
        assert result["closure_requested_by"] is None

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_get_status_not_found(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test getting status for non-existent company."""
        from portal.backend.src.utils.exceptions import NotFoundError

        mock_company_repo_cls.return_value.get.return_value = None

        service = closure_service_module.ClosureService()

        with pytest.raises(NotFoundError):
            service.get_closure_status("comp_nonexistent")


class TestProcessPendingClosures:
    """Tests for process_pending_closures method."""

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_process_expired_closures(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test processing companies with expired grace periods."""
        mock_company = create_mock_company(
            company_id="comp_expired",
            is_pending=True,
            days_until_deletion=-1,  # Expired
        )
        mock_company.status = CompanyStatus.PENDING_CLOSURE
        mock_company_repo_cls.return_value.list_pending_closures.return_value = [mock_company]
        mock_company_repo_cls.return_value.mark_deleted.return_value = None

        service = closure_service_module.ClosureService()
        # Mock all deletion cascade methods
        service._delete_api_keys = MagicMock()
        service._delete_approvers_and_policies = MagicMock()
        service._delete_projects_and_webhooks = MagicMock()
        service._delete_invitations = MagicMock()
        service._delete_usage_metrics = MagicMock()
        service._delete_users = MagicMock()

        result = service.process_pending_closures()

        assert len(result) == 1
        assert result[0] == "comp_expired"
        service._delete_api_keys.assert_called_once()
        mock_company_repo_cls.return_value.mark_deleted.assert_called_once()

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_process_no_expired_closures(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test processing when no companies have expired grace periods."""
        mock_company_repo_cls.return_value.list_pending_closures.return_value = []

        service = closure_service_module.ClosureService()
        result = service.process_pending_closures()

        assert len(result) == 0

    @patch.object(closure_service_module, "CompanyRepository")
    @patch.object(closure_service_module, "UserRepository")
    @patch.object(closure_service_module, "boto3")
    def test_process_handles_deletion_failure(self, mock_boto3, mock_user_repo_cls, mock_company_repo_cls):
        """Test that deletion failures don't stop processing other companies."""
        mock_company = create_mock_company(
            company_id="comp_expired",
            is_pending=True,
        )
        mock_company.status = CompanyStatus.PENDING_CLOSURE
        mock_company_repo_cls.return_value.list_pending_closures.return_value = [mock_company]

        service = closure_service_module.ClosureService()
        # Make deletion fail
        service._execute_deletion_cascade = MagicMock(side_effect=Exception("Deletion failed"))

        result = service.process_pending_closures()

        # Should return empty list (failed deletion)
        assert len(result) == 0
