"""
Integration test for agent callback notifications.

Tests:
- Agent callback triggered on decision (request.decided event)
- Agent callback triggered on expiry (request.expired event)
- HMAC signature verification
- Callback payload structure
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from time import sleep
from unittest.mock import Mock, patch

import pytest

from src.models.decision_request import DecisionRequest
from src.services.agent_callback_service import AgentCallbackService

# Global variable to capture callback data in test server
callback_received = None


class CallbackTestHandler(BaseHTTPRequestHandler):
    """
    Test HTTP server handler to receive and validate callbacks.
    """

    def do_POST(self):
        """Handle POST request from agent callback."""
        global callback_received

        # Read request body
        content_length = int(self.headers["Content-Length"])
        body = self.rfile.read(content_length)

        # Capture callback data
        callback_received = {"headers": dict(self.headers), "body": body.decode("utf-8"), "path": self.path}

        # Send 200 OK response
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"success": true}')

    def log_message(self, format, *args):
        """Suppress server logs during tests."""
        pass


def start_callback_server(port=8765):
    """
    Start test HTTP server to receive callbacks.

    Returns:
        HTTPServer instance
    """
    server = HTTPServer(("localhost", port), CallbackTestHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    sleep(0.1)  # Give server time to start
    return server


def verify_signature(payload_json: str, signature_header: str, secret: str) -> bool:
    """
    Verify HMAC-SHA256 signature from callback.

    Args:
        payload_json: JSON payload
        signature_header: X-Lassare-Signature header value (e.g., "sha256=abc123...")
        secret: Callback secret

    Returns:
        True if signature is valid
    """
    if not signature_header.startswith("sha256="):
        return False

    received_signature = signature_header[7:]  # Remove "sha256=" prefix

    # Compute expected signature
    expected_signature = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

    # Constant-time comparison
    return hmac.compare_digest(received_signature, expected_signature)


def create_test_timestamps(urgency: str = "standard") -> dict[str, str]:
    """
    Create test timestamps for DecisionRequest based on urgency.

    Args:
        urgency: "critical", "standard", or "extended"

    Returns:
        Dict with created_at, reminder_at, escalate_at, expires_at
    """
    created_at = datetime.now(UTC)

    # Timing profiles from escalation_policy.py DEFAULT_TIMING_PROFILES
    timing_map = {
        "critical": {"reminder": 2, "escalation": 5, "expiry": 10},
        "standard": {"reminder": 15, "escalation": 60, "expiry": 150},
        "extended": {"reminder": 60, "escalation": 1440, "expiry": 2880},
    }

    timing = timing_map.get(urgency, timing_map["standard"])

    return {
        "created_at": created_at.isoformat(),
        "reminder_at": (created_at + timedelta(minutes=timing["reminder"])).isoformat(),
        "escalate_at": (created_at + timedelta(minutes=timing["escalation"])).isoformat(),
        "expires_at": (created_at + timedelta(minutes=timing["expiry"])).isoformat(),
    }


@pytest.fixture
def callback_server():
    """Start test callback server and clean up after test."""
    global callback_received
    callback_received = None

    server = start_callback_server(port=8765)
    yield server
    server.shutdown()


@pytest.fixture
def agent_callback_service():
    """Create AgentCallbackService instance."""
    return AgentCallbackService()


class TestAgentCallbackDecisionEvent:
    """Test agent callbacks for decision events."""

    def test_decision_callback_with_valid_signature(self, agent_callback_service, callback_server):
        """
        Test agent callback on decision with HMAC signature verification.

        Flow:
        1. Create DecisionRequest with callback_url and callback_secret
        2. Submit decision
        3. Verify callback received
        4. Verify HMAC signature
        5. Verify payload structure
        """
        global callback_received

        # Step 1: Create request with callback configuration
        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_test_callback",
            company_id="comp_123",
            project_id="proj_456",
            title="Test decision with callback",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url="http://localhost:8765/callback",
            callback_secret="test_secret_123",
            status="pending",
            **timestamps,
        )

        # Step 2: Send decision callback
        success = agent_callback_service.send_decision_callback(
            request=request, decision="approve", decided_by="user_789", decided_at=datetime.now(UTC).isoformat()
        )

        # Step 3: Verify callback received
        assert success is True, "Callback should succeed"
        assert callback_received is not None, "Callback should have been received"

        # Step 4: Verify HMAC signature
        signature_header = callback_received["headers"].get("X-Lassare-Signature")
        assert signature_header is not None, "Signature header should be present"

        payload_json = callback_received["body"]
        signature_valid = verify_signature(payload_json, signature_header, "test_secret_123")
        assert signature_valid is True, "HMAC signature should be valid"

        # Step 5: Verify payload structure
        payload = json.loads(payload_json)

        assert payload["event"] == "request.decided"
        assert "timestamp" in payload
        assert payload["request"]["requestId"] == "req_test_callback"
        assert payload["request"]["companyId"] == "comp_123"
        assert payload["request"]["projectId"] == "proj_456"
        assert payload["decision"] == "approve"
        assert payload["decidedBy"] == "user_789"
        assert "decidedAt" in payload

    def test_decision_callback_without_secret(self, agent_callback_service, callback_server):
        """Test callback without HMAC signature (no secret provided)."""
        global callback_received
        callback_received = None

        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_no_secret",
            company_id="comp_123",
            project_id="proj_456",
            title="Test without secret",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url="http://localhost:8765/callback",
            callback_secret=None,  # No secret
            status="pending",
            **timestamps,
        )

        success = agent_callback_service.send_decision_callback(
            request=request, decision="deny", decided_by="user_456", decided_at=datetime.now(UTC).isoformat()
        )

        assert success is True
        assert callback_received is not None

        # Should not have signature header
        assert "X-Lassare-Signature" not in callback_received["headers"]

    def test_decision_callback_no_url_configured(self, agent_callback_service):
        """Test callback skipped when no callback_url configured."""
        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_no_url",
            company_id="comp_123",
            project_id="proj_456",
            title="Test without URL",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url=None,  # No callback URL
            status="pending",
            **timestamps,
        )

        success = agent_callback_service.send_decision_callback(
            request=request, decision="approve", decided_by="user_123", decided_at=datetime.now(UTC).isoformat()
        )

        # Should return False (no callback sent)
        assert success is False


class TestAgentCallbackExpiredEvent:
    """Test agent callbacks for expiry events."""

    def test_expired_callback_with_signature(self, agent_callback_service, callback_server):
        """Test agent callback on request expiry."""
        global callback_received
        callback_received = None

        timestamps = create_test_timestamps("critical")
        request = DecisionRequest(
            request_id="req_expired",
            company_id="comp_123",
            project_id="proj_456",
            title="Test expiry callback",
            description=None,
            context_payload={},
            urgency="critical",
            callback_url="http://localhost:8765/callback",
            callback_secret="expiry_secret_456",
            status="expired",
            **timestamps,
        )

        expired_at = datetime.now(UTC).isoformat()
        success = agent_callback_service.send_expired_callback(request=request, expired_at=expired_at)

        assert success is True
        assert callback_received is not None

        # Verify signature
        signature_header = callback_received["headers"].get("X-Lassare-Signature")
        payload_json = callback_received["body"]
        signature_valid = verify_signature(payload_json, signature_header, "expiry_secret_456")
        assert signature_valid is True

        # Verify payload
        payload = json.loads(payload_json)
        assert payload["event"] == "request.expired"
        assert payload["expiredAt"] == expired_at
        assert payload["reason"] == "timeout"


class TestAgentCallbackEscalatedEvent:
    """Test agent callbacks for escalation events."""

    def test_escalated_callback_with_signature(self, agent_callback_service, callback_server):
        """Test agent callback on request escalation."""
        global callback_received
        callback_received = None

        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_escalated",
            company_id="comp_123",
            project_id="proj_456",
            title="Test escalation callback",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url="http://localhost:8765/callback",
            callback_secret="escalation_secret_789",
            status="pending",
            **timestamps,
        )

        escalated_at = datetime.now(UTC).isoformat()
        success = agent_callback_service.send_escalated_callback(
            request=request, escalated_to="secondary_approver@example.com", escalated_at=escalated_at
        )

        assert success is True
        assert callback_received is not None

        # Verify signature
        signature_header = callback_received["headers"].get("X-Lassare-Signature")
        payload_json = callback_received["body"]
        signature_valid = verify_signature(payload_json, signature_header, "escalation_secret_789")
        assert signature_valid is True

        # Verify payload
        payload = json.loads(payload_json)
        assert payload["event"] == "request.escalated"
        assert payload["escalatedTo"] == "secondary_approver@example.com"
        assert payload["escalatedAt"] == escalated_at


class TestCallbackFailureScenarios:
    """Test callback failure handling."""

    def test_callback_timeout(self, agent_callback_service):
        """Test callback timeout handling."""
        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_timeout",
            company_id="comp_123",
            project_id="proj_456",
            title="Test timeout",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url="http://localhost:9999/callback",  # Non-existent server
            callback_secret="timeout_secret",
            status="pending",
            **timestamps,
        )

        with patch("requests.post", side_effect=Exception("Connection timeout")):
            success = agent_callback_service.send_decision_callback(
                request=request, decision="approve", decided_by="user_123", decided_at=datetime.now(UTC).isoformat()
            )

            # Should return False but not raise exception
            assert success is False

    def test_callback_http_error(self, agent_callback_service):
        """Test callback with HTTP error response."""
        timestamps = create_test_timestamps("standard")
        request = DecisionRequest(
            request_id="req_http_error",
            company_id="comp_123",
            project_id="proj_456",
            title="Test HTTP error",
            description=None,
            context_payload={},
            urgency="standard",
            callback_url="http://localhost:8765/callback",
            callback_secret="error_secret",
            status="pending",
            **timestamps,
        )

        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        with patch("requests.post", return_value=mock_response):
            success = agent_callback_service.send_decision_callback(
                request=request, decision="approve", decided_by="user_123", decided_at=datetime.now(UTC).isoformat()
            )

            # Should return False for non-2xx response
            assert success is False


class TestSignatureVerification:
    """Test HMAC signature computation and verification."""

    def test_signature_consistency(self, agent_callback_service):
        """Test signature is consistent for same payload and secret."""
        payload = '{"event":"test","data":"value"}'
        secret = "test_secret"

        sig1 = agent_callback_service._compute_signature(payload, secret)
        sig2 = agent_callback_service._compute_signature(payload, secret)

        assert sig1 == sig2

    def test_signature_changes_with_payload(self, agent_callback_service):
        """Test signature changes when payload changes."""
        secret = "test_secret"

        sig1 = agent_callback_service._compute_signature('{"event":"test1"}', secret)
        sig2 = agent_callback_service._compute_signature('{"event":"test2"}', secret)

        assert sig1 != sig2

    def test_signature_changes_with_secret(self, agent_callback_service):
        """Test signature changes when secret changes."""
        payload = '{"event":"test"}'

        sig1 = agent_callback_service._compute_signature(payload, "secret1")
        sig2 = agent_callback_service._compute_signature(payload, "secret2")

        assert sig1 != sig2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
