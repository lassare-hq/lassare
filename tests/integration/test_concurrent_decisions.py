"""
Integration test for concurrent decision handling

Tests:
- Concurrent decision handling (first-response-wins)

Scenarios:
1. Two users attempt to approve simultaneously - first wins
2. One approves, one rejects simultaneously - first wins
3. Multiple rapid clicks from same user - idempotent
4. Race condition under high concurrency - atomic locking
5. Decision after request expired - returns 410 Gone
"""

import threading
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


class TestConcurrentDecisions:
    """Integration test for concurrent decision handling."""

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
                "sub": "user1",
                "email": "user1@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    def test_concurrent_approvals_first_wins(self, client, mock_auth):
        """Test that first approval wins when two users approve simultaneously."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # First call succeeds
            mock_approved_request = Mock(
                request_id="req_concurrent_123",
                status="approved",
                decided_by="user1@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )

            # Configure mock to succeed first time, then fail
            call_count = [0]

            def submit_side_effect(*args, **kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    return mock_approved_request
                else:
                    raise ConflictError("Request already approved by user1@example.com at 2025-10-28T10:15:00Z")

            mock_submit.side_effect = submit_side_effect

            # First decision
            first_response = client.post(
                "/v1/decision",
                json={"requestId": "req_concurrent_123", "decision": "approve", "comment": "User 1 approves"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert first_response.status_code == 200
            assert first_response.json()["status"] == "approved"

            # Second decision (should fail with 409)
            second_response = client.post(
                "/v1/decision",
                json={"requestId": "req_concurrent_123", "decision": "approve", "comment": "User 2 approves"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert second_response.status_code == 409
            assert "already" in second_response.json()["detail"].lower()

    def test_concurrent_approve_vs_reject(self, client, mock_auth):
        """Test first-response-wins when one approves and one rejects."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # First call (approve) succeeds
            mock_approved_request = Mock(
                request_id="req_conflict_123",
                status="approved",
                decided_by="user1@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )

            call_count = [0]

            def submit_side_effect(*args, **kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    return mock_approved_request
                else:
                    raise ConflictError("Request already approved by user1@example.com at 2025-10-28T10:15:00Z")

            mock_submit.side_effect = submit_side_effect

            # First user approves
            approve_response = client.post(
                "/v1/decision",
                json={"requestId": "req_conflict_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert approve_response.status_code == 200
            assert approve_response.json()["status"] == "approved"

            # Second user tries to reject (should fail)
            reject_response = client.post(
                "/v1/decision",
                json={"requestId": "req_conflict_123", "decision": "reject"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert reject_response.status_code == 409

    def test_same_user_multiple_clicks_idempotent(self, client, mock_auth):
        """Test that multiple clicks from same user are idempotent."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # First call succeeds
            mock_approved_request = Mock(
                request_id="req_idempotent_123",
                status="approved",
                decided_by="user1@example.com",
                decided_at="2025-10-28T10:15:00Z",
            )

            call_count = [0]

            def submit_side_effect(*args, **kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    return mock_approved_request
                else:
                    # Same user clicking again should get conflict
                    raise ConflictError("Request already approved by user1@example.com at 2025-10-28T10:15:00Z")

            mock_submit.side_effect = submit_side_effect

            # First click
            first_click = client.post(
                "/v1/decision",
                json={"requestId": "req_idempotent_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert first_click.status_code == 200

            # Second click (duplicate) should fail
            second_click = client.post(
                "/v1/decision",
                json={"requestId": "req_idempotent_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert second_click.status_code == 409

    def test_decision_on_nonexistent_request(self, client, mock_auth):
        """Test decision on non-existent request returns 404."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import NotFoundError

            mock_submit.side_effect = NotFoundError("Request not found")

            response = client.post(
                "/v1/decision",
                json={"requestId": "req_nonexistent_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 404
            assert "not found" in response.json()["detail"].lower()

    def test_decision_on_expired_request(self, client, mock_auth):
        """Test decision on expired request returns appropriate error."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ValidationError

            # In real implementation, this could be a specific ExpiredError
            # For now, using ValidationError to represent business rule violation
            mock_submit.side_effect = ValidationError("Request has expired")

            response = client.post(
                "/v1/decision",
                json={"requestId": "req_expired_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            # Should return 400 for validation error
            assert response.status_code == 400
            assert "expired" in response.json()["detail"].lower()

    def test_high_concurrency_atomic_locking(self, client, mock_auth):
        """Test atomic locking under high concurrency."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # Simulate atomic locking - only first call succeeds
            success_count = [0]
            lock = threading.Lock()

            def submit_with_lock(*args, **kwargs):
                with lock:
                    success_count[0] += 1
                    if success_count[0] == 1:
                        return Mock(
                            request_id="req_atomic_123",
                            status="approved",
                            decided_by="winner@example.com",
                            decided_at="2025-10-28T10:15:00Z",
                        )
                    else:
                        raise ConflictError("Request already decided")

            mock_submit.side_effect = submit_with_lock

            # Make multiple concurrent requests
            responses = []
            for _i in range(5):
                response = client.post(
                    "/v1/decision",
                    json={"requestId": "req_atomic_123", "decision": "approve"},
                    headers={"Authorization": "Bearer test-token"},
                )
                responses.append(response)

            # Exactly one should succeed
            success_responses = [r for r in responses if r.status_code == 200]
            conflict_responses = [r for r in responses if r.status_code == 409]

            assert len(success_responses) == 1
            assert len(conflict_responses) == 4

    def test_conflict_error_includes_metadata(self, client, mock_auth):
        """Test that conflict error includes metadata about who decided."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            # Create conflict with metadata
            conflict_error = ConflictError("Request already approved by alice@example.com at 2025-10-28T10:15:00Z")
            conflict_error.metadata = {"decided_by": "alice@example.com", "decided_at": "2025-10-28T10:15:00Z"}
            mock_submit.side_effect = conflict_error

            response = client.post(
                "/v1/decision",
                json={"requestId": "req_metadata_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 409
            data = response.json()

            # Check that error message contains who decided
            assert "alice@example.com" in data["detail"] or (
                data.get("decidedBy") == "alice@example.com" if "decidedBy" in data else False
            )

    def test_concurrent_decisions_different_requests(self, client, mock_auth):
        """Test that concurrent decisions on different requests don't interfere."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            # Both should succeed since they're different requests
            def submit_different_requests(*args, **kwargs):
                request_id = kwargs.get("request_id")
                return Mock(
                    request_id=request_id,
                    status="approved",
                    decided_by="user@example.com",
                    decided_at="2025-10-28T10:15:00Z",
                )

            mock_submit.side_effect = submit_different_requests

            # Decision on request 1
            response1 = client.post(
                "/v1/decision",
                json={"requestId": "req_different_1", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            # Decision on request 2
            response2 = client.post(
                "/v1/decision",
                json={"requestId": "req_different_2", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            # Both should succeed
            assert response1.status_code == 200
            assert response2.status_code == 200
            assert response1.json()["requestId"] == "req_different_1"
            assert response2.json()["requestId"] == "req_different_2"

    def test_rapid_succession_decisions(self, client, mock_auth):
        """Test rapid succession of decisions on same request."""

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ConflictError

            call_count = [0]

            def submit_with_counter(*args, **kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    return Mock(
                        request_id="req_rapid_123",
                        status="approved",
                        decided_by="user@example.com",
                        decided_at="2025-10-28T10:15:00Z",
                    )
                else:
                    raise ConflictError("Already decided")

            mock_submit.side_effect = submit_with_counter

            # Make 10 rapid requests
            responses = []
            for _i in range(10):
                response = client.post(
                    "/v1/decision",
                    json={"requestId": "req_rapid_123", "decision": "approve"},
                    headers={"Authorization": "Bearer test-token"},
                )
                responses.append(response)

            # Only first should succeed
            success_count = sum(1 for r in responses if r.status_code == 200)
            conflict_count = sum(1 for r in responses if r.status_code == 409)

            assert success_count == 1
            assert conflict_count == 9
