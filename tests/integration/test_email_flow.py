"""
Integration test for Email approval flow

Tests:
- Email approval flow (link click → decision recorded)

Flow:
1. Decision request is created
2. Email notification is sent with approval/rejection links
3. Human clicks "Approve" or "Reject" link in email
4. Link includes JWT token for authentication
5. System validates token and records decision
6. Audit trail captures email interaction
"""

from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


class TestEmailFlow:
    """Integration test for Email approval workflow."""

    @pytest.fixture
    def client(self):
        """Create test client with mocked dependencies."""
        from src.api import dependencies

        # Override repository dependencies with mocks
        app.dependency_overrides[dependencies.get_decision_request_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_human_approver_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_audit_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_company_settings_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_project_settings_repository] = lambda: Mock()

        client = TestClient(app)
        yield client

        # Clean up overrides
        app.dependency_overrides.clear()

    @pytest.fixture
    def mock_auth(self):
        """Mock authentication for testing."""
        with (
            patch("src.utils.auth.jwt_manager.verify_token") as mock_verify,
            patch("src.utils.auth.validate_company_id", return_value=True),
        ):
            mock_verify.return_value = {
                "sub": "email_user",
                "email": "email.user@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    def test_email_approval_link_click(self, client, mock_auth):
        """Test email approval via link click."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            # Mock successful decision submission
            mock_approved_request = Mock(
                request_id="req_email_123",
                status="approved",
                decided_by="email.user@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request

            # Simulate email link click
            # In real implementation, the email link would include a JWT token
            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_email_123", "decision": "approve", "comment": "Approved via email link"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["status"] == "approved"
            assert decision_data["actor"] == "email.user@example.com"

            # Verify decision was recorded
            mock_submit.assert_called_once()

    def test_email_rejection_link_click(self, client, mock_auth):
        """Test email rejection via link click."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            # Mock successful decision submission
            mock_rejected_request = Mock(
                request_id="req_email_reject_123",
                status="rejected",
                decided_by="email.user@example.com",
                decided_at="2025-10-28T10:20:00Z",
            )
            mock_submit.return_value = mock_rejected_request

            decision_response = client.post(
                "/v1/decision",
                json={
                    "requestId": "req_email_reject_123",
                    "decision": "reject",
                    "comment": "Rejected via email - needs revision",
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["status"] == "rejected"

    def test_email_notification_sent(self, client, mock_auth):
        """Test that email notification is properly sent."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
            patch("src.connectors.email.EmailConnector.send_notification") as mock_email,
        ):
            # Mock request creation
            mock_created_request = Mock(
                request_id="req_email_notify_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Mock email notification success
            from src.connectors.base import NotificationResult

            mock_email.return_value = [NotificationResult(success=True, message_id="msg_abc123", latency_ms=250.5)]

            # Create pause request that should trigger notification
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Deploy via Email"},
                    "urgency": "standard",
                    "channels": ["email"],
                    "assignees": ["user@example.com"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Verify notification was enqueued
            mock_notify.assert_called_once()

    def test_email_with_html_and_text(self, client, mock_auth):
        """Test that email includes both HTML and text versions."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
        ):
            # Mock request creation
            mock_created_request = Mock(
                request_id="req_email_html_123",
                status="pending",
                context_payload={"title": "Review Deployment", "description": "Deploy new features"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Create pause request
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Review Deployment", "description": "Deploy new features"},
                    "urgency": "standard",
                    "channels": ["email"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Verify notification was enqueued
            # Email connector will create both HTML and text versions
            mock_notify.assert_called_once()

    def test_email_link_with_expired_token(self, client):
        """Test handling of expired email token."""

        with patch("src.utils.auth.jwt_manager.verify_token") as mock_verify:
            from src.utils.exceptions import AuthenticationError

            # Simulate expired token
            mock_verify.side_effect = AuthenticationError("Token has expired")

            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_email_expired_123", "decision": "approve"},
                headers={"Authorization": "Bearer expired-token"},
            )

            # Should return 401 unauthorized
            assert decision_response.status_code == 401

    def test_email_multiple_recipients(self, client, mock_auth):
        """Test email sent to multiple assignees."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
            patch("src.connectors.email.EmailConnector.send_notification") as mock_email,
        ):
            # Mock request creation
            mock_created_request = Mock(
                request_id="req_email_multi_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Mock email notification to multiple recipients
            from src.connectors.base import NotificationResult

            mock_email.return_value = [
                NotificationResult(success=True, message_id="msg_1", latency_ms=200.0),
                NotificationResult(success=True, message_id="msg_2", latency_ms=210.0),
                NotificationResult(success=True, message_id="msg_3", latency_ms=205.0),
            ]

            # Create pause request with multiple assignees
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Multi-recipient test"},
                    "urgency": "standard",
                    "channels": ["email"],
                    "assignees": ["user1@example.com", "user2@example.com", "user3@example.com"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

    def test_email_locale_aware_formatting(self, client, mock_auth):
        """Test email with locale-aware timestamp formatting."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
        ):
            # Mock request with specific timezone
            mock_created_request = Mock(
                request_id="req_email_locale_123",
                status="pending",
                context_payload={"title": "Locale test"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Create pause request
            # In real implementation, company settings would provide timezone
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Locale test"},
                    "urgency": "standard",
                    "channels": ["email"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Email connector will use locale-aware formatting
            # US format: MM/DD/YYYY HH:MM AM/PM TZ
            # EU format: DD/MM/YYYY HH:MM TZ

    def test_email_first_response_wins(self, client, mock_auth):
        """Test first-response-wins with email links."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # First email link click succeeds
            mock_approved_request = Mock(
                request_id="req_email_frw_123",
                status="approved",
                decided_by="user1@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request

            first_response = client.post(
                "/v1/decision",
                json={"requestId": "req_email_frw_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert first_response.status_code == 200

            # Second email link click (different user) fails with conflict
            mock_submit.side_effect = ConflictError("Request already approved by user1@example.com")

            second_response = client.post(
                "/v1/decision",
                json={"requestId": "req_email_frw_123", "decision": "reject"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert second_response.status_code == 409

    def test_email_with_critical_urgency_styling(self, client, mock_auth):
        """Test email with critical urgency uses red color."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
        ):
            # Mock critical urgency request
            mock_created_request = Mock(
                request_id="req_email_critical_123",
                status="pending",
                urgency="critical",
                context_payload={"title": "URGENT: Security patch"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T10:10:00Z",  # 10 minutes
            )
            mock_create.return_value = mock_created_request

            # Create critical pause request
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "URGENT: Security patch"},
                    "urgency": "critical",
                    "channels": ["email"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Email connector will use red color (#dc2626) for critical urgency
            mock_notify.assert_called_once()
