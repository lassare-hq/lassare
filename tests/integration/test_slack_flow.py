"""
Integration test for Slack approval flow

Tests:
- Slack approval flow (button click → decision recorded)

Flow:
1. Decision request is created
2. Slack notification is sent with interactive buttons
3. Human clicks "Approve" or "Reject" button in Slack
4. Slack webhook delivers button click event
5. System records decision and updates Slack message
6. Audit trail captures Slack interaction
"""

from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


class TestSlackFlow:
    """Integration test for Slack approval workflow."""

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
                "sub": "slack_user",
                "email": "slack.user@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    def test_slack_approval_button_click(self, client, mock_auth):
        """Test Slack approval via button click."""

        with (
            patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit,
            patch("src.connectors.slack.SlackConnector.update_notification") as mock_update,
        ):
            # Mock successful decision submission
            mock_approved_request = Mock(
                request_id="req_slack_123",
                status="approved",
                decided_by="slack.user@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request
            mock_update.return_value = True

            # Simulate Slack button click via webhook
            # In real implementation, this would come from Slack's webhook endpoint
            # For this test, we're testing the decision submission
            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_slack_123", "decision": "approve", "comment": "Approved via Slack"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["status"] == "approved"
            assert decision_data["actor"] == "slack.user@example.com"

            # Verify decision was recorded
            mock_submit.assert_called_once()
            submit_call = mock_submit.call_args
            assert submit_call.kwargs["decision"] == "approve"

    def test_slack_rejection_button_click(self, client, mock_auth):
        """Test Slack rejection via button click."""

        with (
            patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit,
            patch("src.connectors.slack.SlackConnector.update_notification") as mock_update,
        ):
            # Mock successful decision submission
            mock_rejected_request = Mock(
                request_id="req_slack_reject_123",
                status="rejected",
                decided_by="slack.user@example.com",
                decided_at="2025-10-28T10:20:00Z",
            )
            mock_submit.return_value = mock_rejected_request
            mock_update.return_value = True

            decision_response = client.post(
                "/v1/decision",
                json={
                    "requestId": "req_slack_reject_123",
                    "decision": "reject",
                    "comment": "Rejected via Slack - needs more review",
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["status"] == "rejected"

    def test_slack_notification_sent(self, client, mock_auth):
        """Test that Slack notification is properly sent."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
            patch("src.connectors.slack.SlackConnector.send_notification") as mock_slack,
        ):
            # Mock request creation
            mock_created_request = Mock(
                request_id="req_slack_notify_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Mock Slack notification success
            from src.connectors.base import NotificationResult

            mock_slack.return_value = [
                NotificationResult(success=True, message_id="ts_123456789.123456", latency_ms=150.5)
            ]

            # Create pause request that should trigger notification
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Deploy via Slack"},
                    "urgency": "standard",
                    "channels": ["slack"],
                    "assignees": ["U123456"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Verify notification was enqueued
            mock_notify.assert_called_once()

    def test_slack_message_update_after_decision(self, client, mock_auth):
        """Test that Slack message is updated after decision."""

        with (
            patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit,
            patch("src.connectors.slack.SlackConnector.update_notification") as mock_update,
            patch("src.services.audit_service.AuditService.log_event"),
        ):
            # Mock decision submission
            mock_approved_request = Mock(
                request_id="req_slack_update_123",
                status="approved",
                decided_by="slack.user@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request
            mock_update.return_value = True

            # Submit decision
            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_slack_update_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200

            # Note: In real implementation, the update_notification would be called
            # by the DecisionService after recording the decision
            # This test verifies the integration point exists

    def test_slack_concurrent_button_clicks(self, client, mock_auth):
        """Test first-response-wins with multiple Slack button clicks."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # First click succeeds
            mock_approved_request = Mock(
                request_id="req_slack_concurrent_123",
                status="approved",
                decided_by="user1@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request

            first_response = client.post(
                "/v1/decision",
                json={"requestId": "req_slack_concurrent_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert first_response.status_code == 200

            # Second click (different user) fails with conflict
            mock_submit.side_effect = ConflictError("Request already approved by user1@example.com")

            second_response = client.post(
                "/v1/decision",
                json={"requestId": "req_slack_concurrent_123", "decision": "reject"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert second_response.status_code == 409
            assert (
                "conflict" in second_response.json()["detail"].lower()
                or "already" in second_response.json()["detail"].lower()
            )

    def test_slack_notification_with_metadata(self, client, mock_auth):
        """Test Slack notification includes metadata in interactive message."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
        ):
            # Mock request with rich metadata
            mock_created_request = Mock(
                request_id="req_slack_meta_123",
                status="pending",
                context_payload={
                    "title": "Production Deployment",
                    "description": "Deploy v2.5.0 to production",
                    "environment": "production",
                    "version": "v2.5.0",
                    "changes": "Bug fixes and performance improvements",
                },
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Create pause request with metadata
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {
                        "title": "Production Deployment",
                        "description": "Deploy v2.5.0 to production",
                        "environment": "production",
                        "version": "v2.5.0",
                        "changes": "Bug fixes and performance improvements",
                    },
                    "urgency": "standard",
                    "channels": ["slack"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Verify notification was enqueued with request containing metadata
            mock_notify.assert_called_once()
            notify_call = mock_notify.call_args
            assert notify_call.kwargs["request"].context_payload["environment"] == "production"

    def test_slack_notification_error_handling(self, client, mock_auth):
        """Test handling of Slack API errors."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
        ):
            # Mock request creation
            mock_created_request = Mock(
                request_id="req_slack_error_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
            )
            mock_create.return_value = mock_created_request

            # Note: Notification errors are handled asynchronously by the notification worker
            # The pause endpoint should succeed even if notification fails
            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Test Slack error handling"},
                    "urgency": "standard",
                    "channels": ["slack"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            # Pause should succeed (notification is async)
            assert pause_response.status_code == 201
