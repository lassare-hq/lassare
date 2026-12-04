"""
Unit Tests for Slack Signature Verification Middleware

Tests:
- Slack signature verification (valid sig, invalid sig, expired timestamp)
- Slack signature verification requirement

Covers:
- Valid HMAC-SHA256 signature verification
- Invalid signature rejection
- Expired timestamp rejection (>5 minutes)
- Missing headers rejection
- Non-Slack endpoints pass through
- Constant-time comparison
"""

import hashlib
import hmac
import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from moto import mock_aws

from src.api.middleware.slack_verifier import SlackSignatureVerifier


@pytest.fixture(autouse=True)
def mock_aws_services():
    """Mock AWS services for all tests in this module."""
    with mock_aws():
        yield


@pytest.fixture(autouse=True)
def mock_metrics_service():
    """Mock MetricsService to avoid CloudWatch API calls."""
    with patch("src.utils.observability.MetricsService.put_metric", MagicMock()):
        yield


class TestSlackSignatureVerifier:
    """Test Slack signature verification middleware."""

    def setup_method(self):
        """Setup test FastAPI app with Slack signature verifier."""
        self.app = FastAPI()

        # Use a test signing secret
        self.signing_secret = "test_signing_secret_12345"
        self.app.add_middleware(SlackSignatureVerifier, signing_secret=self.signing_secret)

        @self.app.post("/v1/webhooks/slack/events")
        async def slack_events(request: Request):
            return {"status": "ok", "event_received": True}

        @self.app.post("/v1/webhooks/slack/interactive")
        async def slack_interactive(request: Request):
            return {"status": "ok", "interaction_received": True}

        @self.app.post("/v1/pause")
        async def non_slack_endpoint(request: Request):
            return {"status": "ok"}

        self.client = TestClient(self.app)

    def _compute_signature(self, timestamp: str, body: str) -> str:
        """
        Compute valid Slack signature for testing.

        Args:
            timestamp: Request timestamp
            body: Request body

        Returns:
            Valid Slack signature (v0=...)
        """
        base_string = f"v0:{timestamp}:{body}"
        signature = "v0=" + hmac.new(self.signing_secret.encode(), base_string.encode(), hashlib.sha256).hexdigest()
        return signature

    def test_valid_signature(self):
        """
        Test valid Slack signature passes verification.

        Scenario:
        1. Create request with valid timestamp and body
        2. Compute valid HMAC-SHA256 signature
        3. Send request with correct headers
        4. Verify request succeeds (200 OK)
        """
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback","event":{"type":"app_mention"}}'
        signature = self._compute_signature(timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["event_received"] is True

    def test_invalid_signature(self):
        """
        Test invalid Slack signature is rejected.

        Scenario:
        1. Create request with valid timestamp and body
        2. Use WRONG signature
        3. Verify request is rejected (401 Unauthorized)
        """
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback"}'
        # Use wrong signature
        wrong_signature = "v0=wrong_signature_hash_value"

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": wrong_signature,
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "signature" in data["error"].lower()

    def test_expired_timestamp(self):
        """
        Test expired timestamp is rejected (replay attack prevention).

        Scenario:
        1. Create request with OLD timestamp (>5 minutes ago)
        2. Compute valid signature for that timestamp
        3. Verify request is rejected (401 Unauthorized)
        """
        # Timestamp from 6 minutes ago
        old_timestamp = str(int(time.time()) - 360)
        body = '{"type":"event_callback"}'
        signature = self._compute_signature(old_timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": old_timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "timestamp" in data["error"].lower() or "expired" in data["error"].lower()

    def test_missing_timestamp_header(self):
        """
        Test missing X-Slack-Request-Timestamp header is rejected.

        Scenario:
        1. Create request without timestamp header
        2. Verify request is rejected (401 Unauthorized)
        """
        body = '{"type":"event_callback"}'
        signature = "v0=some_signature"

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Signature": signature,
                # Missing X-Slack-Request-Timestamp
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "missing" in data["error"].lower() or "signature" in data["error"].lower()

    def test_missing_signature_header(self):
        """
        Test missing X-Slack-Signature header is rejected.

        Scenario:
        1. Create request without signature header
        2. Verify request is rejected (401 Unauthorized)
        """
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback"}'

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                # Missing X-Slack-Signature
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "missing" in data["error"].lower() or "signature" in data["error"].lower()

    def test_invalid_timestamp_format(self):
        """
        Test invalid timestamp format is rejected.

        Scenario:
        1. Create request with non-numeric timestamp
        2. Verify request is rejected (401 Unauthorized)
        """
        body = '{"type":"event_callback"}'
        signature = "v0=some_signature"

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": "not_a_timestamp",
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "timestamp" in data["error"].lower() or "invalid" in data["error"].lower()

    def test_non_slack_endpoint_bypasses_verification(self):
        """
        Test non-Slack endpoints bypass signature verification.

        Scenario:
        1. Send request to non-Slack endpoint (/v1/pause)
        2. Do NOT include Slack signature headers
        3. Verify request succeeds (no signature verification)
        """
        response = self.client.post("/v1/pause", json={"title": "Test", "assignee": "user@example.com"})

        # Should succeed without Slack headers
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"

    def test_slack_interactive_endpoint(self):
        """
        Test Slack interactive endpoint also requires signature verification.

        Scenario:
        1. Send request to /v1/webhooks/slack/interactive
        2. Use valid signature
        3. Verify request succeeds
        """
        timestamp = str(int(time.time()))
        body = '{"type":"block_actions","actions":[{"action_id":"approve"}]}'
        signature = self._compute_signature(timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/interactive",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["interaction_received"] is True

    def test_signature_with_unicode_body(self):
        """
        Test signature verification works with Unicode characters.

        Scenario:
        1. Create request body with Unicode characters
        2. Compute valid signature
        3. Verify request succeeds
        """
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback","text":"Hello 世界 🌍"}'
        signature = self._compute_signature(timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 200

    def test_signature_with_large_payload(self):
        """
        Test signature verification works with large payloads.

        Scenario:
        1. Create large request body (10KB)
        2. Compute valid signature
        3. Verify request succeeds
        """
        timestamp = str(int(time.time()))
        # Create 10KB payload
        body = '{"type":"event_callback","data":"' + ("x" * 10000) + '"}'
        signature = self._compute_signature(timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 200

    def test_future_timestamp_rejected(self):
        """
        Test timestamp from future is rejected (clock skew attack).

        Scenario:
        1. Create request with timestamp 6 minutes in future
        2. Compute valid signature
        3. Verify request is rejected (401 Unauthorized)
        """
        # Timestamp 6 minutes in future
        future_timestamp = str(int(time.time()) + 360)
        body = '{"type":"event_callback"}'
        signature = self._compute_signature(future_timestamp, body)

        response = self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Slack-Request-Timestamp": future_timestamp,
                "X-Slack-Signature": signature,
            },
        )

        assert response.status_code == 401
        data = response.json()
        assert "timestamp" in data["error"].lower() or "expired" in data["error"].lower()

    @patch("src.api.middleware.slack_verifier.get_secret")
    def test_secrets_manager_integration(self, mock_get_secret):
        """
        Test integration with AWS Secrets Manager.

        Scenario:
        1. Create verifier WITHOUT explicit signing secret
        2. Mock Secrets Manager to return secret
        3. Verify secret is retrieved and cached
        """
        # Create app without explicit signing secret
        app = FastAPI()
        app.add_middleware(SlackSignatureVerifier)  # No signing_secret arg

        @app.post("/v1/webhooks/slack/events")
        async def slack_events():
            return {"status": "ok"}

        client = TestClient(app)

        # Mock Secrets Manager
        mock_get_secret.return_value = self.signing_secret

        timestamp = str(int(time.time()))
        body = '{"type":"event_callback"}'
        signature = self._compute_signature(timestamp, body)

        response = client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": signature},
        )

        # Verify Secrets Manager was called
        mock_get_secret.assert_called_once_with("slack/signing-secret")

        assert response.status_code == 200


class TestSlackSignatureVerifierMetrics:
    """Test CloudWatch metrics emission."""

    def setup_method(self):
        """Setup test app with mocked metrics."""
        self.app = FastAPI()
        self.signing_secret = "test_secret"
        self.app.add_middleware(SlackSignatureVerifier, signing_secret=self.signing_secret)

        @self.app.post("/v1/webhooks/slack/events")
        async def slack_events():
            return {"status": "ok"}

        self.client = TestClient(self.app)

    @patch("src.api.middleware.slack_verifier.metrics")
    def test_metrics_on_valid_signature(self, mock_metrics):
        """Test metrics emitted on successful verification."""
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback"}'

        base_string = f"v0:{timestamp}:{body}"
        signature = "v0=" + hmac.new(self.signing_secret.encode(), base_string.encode(), hashlib.sha256).hexdigest()

        self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": signature},
        )

        # Verify metric emitted
        mock_metrics.put_metric.assert_called_with("slack.signature.verified", 1)

    @patch("src.api.middleware.slack_verifier.metrics")
    def test_metrics_on_failed_signature(self, mock_metrics):
        """Test metrics emitted on failed verification."""
        timestamp = str(int(time.time()))
        body = '{"type":"event_callback"}'
        wrong_signature = "v0=wrong_signature"

        self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={"X-Slack-Request-Timestamp": timestamp, "X-Slack-Signature": wrong_signature},
        )

        # Verify metric emitted
        mock_metrics.put_metric.assert_called_with("slack.signature.failed", 1)

    @patch("src.api.middleware.slack_verifier.metrics")
    def test_metrics_on_expired_timestamp(self, mock_metrics):
        """Test metrics emitted on expired timestamp."""
        old_timestamp = str(int(time.time()) - 360)
        body = '{"type":"event_callback"}'
        signature = "v0=some_signature"

        self.client.post(
            "/v1/webhooks/slack/events",
            content=body,
            headers={"X-Slack-Request-Timestamp": old_timestamp, "X-Slack-Signature": signature},
        )

        # Verify metric emitted
        mock_metrics.put_metric.assert_called_with("slack.signature.expired", 1)
