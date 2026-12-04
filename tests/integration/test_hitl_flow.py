"""
Integration test for end-to-end HITL flow

Tests:
- End-to-end HITL flow (pause → notify → approve → resume)

Flow:
1. Agent pauses with POST /v1/pause
2. System creates decision request
3. System enqueues notification
4. Human approves via POST /v1/decision
5. System records decision with audit trail
6. Agent retrieves result via GET /v1/requests/{id}
"""

from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


class TestHITLFlow:
    """Integration test for complete HITL workflow."""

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
                "sub": "user123",
                "email": "test@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    def test_complete_hitl_flow(self, client, mock_auth):
        """Test complete HITL flow from pause to decision."""

        # Mock services
        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
            patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit,
            patch("src.services.request_service.RequestService.get_decision_request") as mock_get,
        ):
            # Step 1: Agent pauses with POST /v1/pause
            mock_created_request = Mock(
                request_id="req_hitl_123",
                project_id="proj_456",
                company_id="comp_123",
                status="pending",
                urgency="standard",
                context_payload={"title": "Deploy to production", "version": "v2.0"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
                reminder_at="2025-10-28T10:15:00Z",
                escalate_at="2025-10-28T11:00:00Z",
                decided_by=None,
                decided_at=None,
            )
            mock_create.return_value = mock_created_request

            pause_response = client.post(
                "/v1/pause",
                json={
                    "projectId": "proj_456",
                    "payload": {"title": "Deploy to production", "version": "v2.0"},
                    "urgency": "standard",
                    "assignees": ["approver@example.com"],
                },
                headers={"Authorization": "Bearer test-token"},
            )

            # Verify pause request succeeded
            assert pause_response.status_code == 201
            pause_data = pause_response.json()
            assert pause_data["requestId"] == "req_hitl_123"
            assert pause_data["status"] == "pending"

            # Verify create_decision_request was called
            mock_create.assert_called_once()
            create_call = mock_create.call_args
            assert create_call.kwargs["project_id"] == "proj_456"
            assert create_call.kwargs["urgency"] == "standard"

            # Verify notification was enqueued
            mock_notify.assert_called_once()
            notify_call = mock_notify.call_args
            assert notify_call.kwargs["request"].request_id == "req_hitl_123"

            # Step 2: Human approves via POST /v1/decision
            mock_approved_request = Mock(
                request_id="req_hitl_123",
                project_id="proj_456",
                company_id="comp_123",
                status="approved",
                urgency="standard",
                context_payload={"title": "Deploy to production", "version": "v2.0"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
                decided_by="approver@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )
            mock_submit.return_value = mock_approved_request

            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_hitl_123", "decision": "approve", "comment": "Deployment looks good"},
                headers={"Authorization": "Bearer test-token"},
            )

            # Verify decision submission succeeded
            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["requestId"] == "req_hitl_123"
            assert decision_data["status"] == "approved"
            assert "decisionId" in decision_data
            assert decision_data["actor"] == "approver@example.com"
            assert "timestamp" in decision_data

            # Verify submit_decision was called
            mock_submit.assert_called_once()
            submit_call = mock_submit.call_args
            assert submit_call.kwargs["request_id"] == "req_hitl_123"
            assert submit_call.kwargs["decision"] == "approve"
            assert submit_call.kwargs["comment"] == "Deployment looks good"

            # Step 3: Agent retrieves result via GET /v1/requests/{id}
            mock_get.return_value = {"request": mock_approved_request}

            get_response = client.get("/v1/requests/req_hitl_123", headers={"Authorization": "Bearer test-token"})

            # Verify retrieval succeeded
            assert get_response.status_code == 200
            get_data = get_response.json()
            assert get_data["requestId"] == "req_hitl_123"
            assert get_data["status"] == "approved"
            assert get_data["decidedBy"] == "approver@example.com"
            assert get_data["decidedAt"] == "2025-10-28T10:15:00Z"

    def test_hitl_flow_with_rejection(self, client, mock_auth):
        """Test HITL flow with human rejection."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
            patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit,
        ):
            # Create request
            mock_created_request = Mock(
                request_id="req_reject_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
            )
            mock_create.return_value = mock_created_request

            pause_response = client.post(
                "/v1/pause",
                json={"projectId": "proj_456", "payload": {"title": "Risky deployment"}, "urgency": "critical"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201

            # Reject decision
            mock_rejected_request = Mock(
                request_id="req_reject_123",
                status="rejected",
                decided_by="approver@example.com",
                decided_at="2025-10-28T10:05:00Z",
            )
            mock_submit.return_value = mock_rejected_request

            decision_response = client.post(
                "/v1/decision",
                json={"requestId": "req_reject_123", "decision": "reject", "comment": "Too risky, need more testing"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert decision_response.status_code == 200
            decision_data = decision_response.json()
            assert decision_data["status"] == "rejected"

    def test_hitl_flow_with_cross_tenant_isolation(self, client, mock_auth):
        """Test that cross-tenant access is properly blocked."""

        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            from src.utils.exceptions import ForbiddenError

            # Simulate cross-tenant access attempt
            mock_get.side_effect = ForbiddenError("Cross-tenant access denied")

            get_response = client.get("/v1/requests/req_other_company", headers={"Authorization": "Bearer test-token"})

            # Verify access was denied
            assert get_response.status_code == 403
            assert "error" in get_response.json() or "detail" in get_response.json()

    def test_hitl_flow_with_critical_urgency(self, client, mock_auth):
        """Test HITL flow with critical urgency (shorter timeouts)."""

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification") as mock_notify,
        ):
            # Create critical urgency request
            mock_created_request = Mock(
                request_id="req_critical_123",
                status="pending",
                urgency="critical",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T10:10:00Z",  # 10 minutes for critical
                reminder_at="2025-10-28T10:02:00Z",  # 2 minutes
                escalate_at="2025-10-28T10:05:00Z",  # 5 minutes
            )
            mock_create.return_value = mock_created_request

            pause_response = client.post(
                "/v1/pause",
                json={"projectId": "proj_456", "payload": {"title": "Critical security patch"}, "urgency": "critical"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert pause_response.status_code == 201
            pause_data = pause_response.json()
            assert pause_data["status"] == "pending"

            # Verify notification was enqueued
            mock_notify.assert_called_once()

    def test_hitl_flow_with_history(self, client, mock_auth):
        """Test retrieving request with audit history."""

        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            # Mock request with history
            mock_request = Mock(
                request_id="req_history_123",
                project_id="proj_456",
                company_id="comp_123",
                status="approved",
                urgency="standard",
                context_payload={"title": "Test"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
                decided_by="approver@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )

            mock_history = [
                Mock(
                    event_id="evt_1",
                    event_type="created",
                    actor="system",
                    timestamp="2025-10-28T10:00:00Z",
                    details={"action": "request_created"},
                ),
                Mock(
                    event_id="evt_2",
                    event_type="notified",
                    actor="system",
                    timestamp="2025-10-28T10:00:01Z",
                    details={"channel": "slack", "recipient": "approver@example.com"},
                ),
                Mock(
                    event_id="evt_3",
                    event_type="decided",
                    actor="approver@example.com",
                    timestamp="2025-10-28T10:15:00Z",
                    details={"decision": "approve", "comment": "LGTM"},
                ),
            ]

            mock_get.return_value = {"request": mock_request, "history": mock_history}

            get_response = client.get(
                "/v1/requests/req_history_123?include=history", headers={"Authorization": "Bearer test-token"}
            )

            assert get_response.status_code == 200
            get_data = get_response.json()
            assert get_data["status"] == "approved"
            assert "history" in get_data
            assert len(get_data["history"]) == 3
            assert get_data["history"][0]["type"] == "created"
            assert get_data["history"][2]["type"] == "decided"
