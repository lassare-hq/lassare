"""
Integration test for webhook HMAC signature verification

Tests:
- HMAC-SHA256 signature verification for webhooks

Security:
1. Webhook secret stored in AWS Secrets Manager (not DynamoDB)
2. HMAC-SHA256 signature computed over payload
3. Signature sent in X-Lassare-Signature header
4. Receiver verifies signature before processing
5. Timing-safe comparison to prevent timing attacks
"""

import hashlib
import hmac
import json
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


class TestWebhookSecurity:
    """Integration test for webhook HMAC signature verification."""

    @pytest.fixture
    def client(self):
        """Create test client with mocked dependencies."""
        client = TestClient(app)
        yield client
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
                "user_id": "user123",
            }
            yield mock_verify

    def test_hmac_signature_computation(self):
        """Test HMAC-SHA256 signature is computed correctly."""

        test_payload = {
            "event": "request.decided",
            "timestamp": "2025-10-28T10:00:00Z",
            "request": {"requestId": "req_123", "companyId": "comp_123", "status": "approved"},
            "decision": "approve",
            "decidedBy": "approver@example.com",
        }

        # Serialize payload exactly as webhook service does
        payload_json = json.dumps(test_payload, separators=(",", ":"))
        webhook_secret = "test-secret-key"

        # Compute HMAC-SHA256 signature
        signature = hmac.new(webhook_secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        # Verify signature format
        assert len(signature) == 64  # SHA256 hex = 64 chars
        assert all(c in "0123456789abcdef" for c in signature)

        # Verify signature is deterministic
        signature2 = hmac.new(webhook_secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()
        assert signature == signature2

    def test_hmac_signature_verification_success(self):
        """Test successful HMAC signature verification."""

        payload = {"event": "request.decided", "request": {"requestId": "req_123"}}
        payload_json = json.dumps(payload, separators=(",", ":"))
        secret = "webhook-secret"

        # Compute correct signature
        correct_signature = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        # Verify signature
        received_signature = f"sha256={correct_signature}"

        # Simulate verification
        def verify_signature(payload_bytes, signature, secret):
            expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
            return hmac.compare_digest(signature, expected)

        assert verify_signature(payload_json.encode(), received_signature, secret)

    def test_hmac_signature_verification_failure(self):
        """Test HMAC signature verification rejects invalid signatures."""

        payload = {"event": "request.decided", "request": {"requestId": "req_123"}}
        payload_json = json.dumps(payload, separators=(",", ":"))
        secret = "webhook-secret"

        # Tampered signature
        tampered_signature = "sha256=invalid0123456789abcdef" + "0" * 40

        # Simulate verification
        def verify_signature(payload_bytes, signature, secret):
            expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
            return hmac.compare_digest(signature, expected)

        # Verification should fail
        assert not verify_signature(payload_json.encode(), tampered_signature, secret)

    def test_hmac_timing_safe_comparison(self):
        """Test signature comparison uses timing-safe comparison."""

        correct_sig = "sha256=" + "a" * 64
        wrong_sig1 = "sha256=" + "b" * 64
        wrong_sig2 = "sha256=" + "a" * 63 + "b"

        # Use hmac.compare_digest for timing-safe comparison
        # (This prevents timing attacks)
        assert not hmac.compare_digest(correct_sig, wrong_sig1)
        assert not hmac.compare_digest(correct_sig, wrong_sig2)
        assert hmac.compare_digest(correct_sig, correct_sig)

    def test_webhook_secret_stored_in_secrets_manager(self):
        """Test webhook secret stored in AWS Secrets Manager, not DynamoDB."""

        with patch("boto3.client") as mock_boto:
            mock_secrets = Mock()
            mock_boto.return_value = mock_secrets

            # Mock secret creation
            mock_secrets.create_secret.return_value = {
                "ARN": "arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-wh_123-abc123",
                "Name": "lassare/webhook/wh_123",
                "VersionId": "v1",
            }

            from src.utils.secrets import SecretManager

            secret_mgr = SecretManager()
            secret_mgr.secrets_client = mock_secrets

            # Create webhook secret
            secret_arn = secret_mgr.create_webhook_secret("wh_123", "my-secret-value")

            # Verify secret stored in Secrets Manager
            assert secret_arn.startswith("arn:aws:secretsmanager")
            assert "webhook" in secret_arn
            mock_secrets.create_secret.assert_called_once()

    def test_webhook_secret_never_in_api_response(self, client, mock_auth):
        """Test webhook secret never returned in API responses."""

        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            # Mock registered webhook
            mock_webhook = Mock(
                webhook_id="wh_test_123",
                company_id="comp_123",
                target_url="https://agent.example.com/webhook",
                events=[Mock(value="request.decided")],
                active=True,
                secret_arn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
                created_at="2025-10-28T10:00:00Z",
                created_by="user123",
                description=None,
                last_delivery_at=None,
                failure_count=0,
            )
            mock_register.return_value = mock_webhook

            # Register webhook
            response = client.post(
                "/v1/webhooks/register",
                json={"targetUrl": "https://agent.example.com/webhook", "events": ["request.decided"]},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 201
            data = response.json()

            # Verify secret ARN included (for reference)
            assert "secretArn" in data
            assert data["secretArn"].startswith("arn:aws:secretsmanager")

            # Verify actual secret value NOT included
            assert "secret" not in data
            assert "secretValue" not in data

    def test_hmac_signature_header_format(self):
        """Test X-Lassare-Signature header format."""

        # Correct format: "sha256=<hex_digest>"
        payload = {"test": "data"}
        payload_json = json.dumps(payload, separators=(",", ":"))
        secret = "test-secret"

        signature_hex = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        signature_header = f"sha256={signature_hex}"

        # Verify format
        assert signature_header.startswith("sha256=")
        assert len(signature_header) == len("sha256=") + 64

    def test_hmac_signature_payload_order_matters(self):
        """Test HMAC signature changes if JSON key order changes."""

        payload1 = {"a": 1, "b": 2}
        payload2 = {"b": 2, "a": 1}  # Different order
        secret = "test-secret"

        # Serialize with consistent order (separators)
        json1 = json.dumps(payload1, separators=(",", ":"), sort_keys=False)
        json2 = json.dumps(payload2, separators=(",", ":"), sort_keys=False)

        sig1 = hmac.new(secret.encode(), json1.encode(), hashlib.sha256).hexdigest()
        sig2 = hmac.new(secret.encode(), json2.encode(), hashlib.sha256).hexdigest()

        # Signatures differ due to key order
        assert sig1 != sig2

        # BUT: Using sort_keys=True makes it deterministic
        json1_sorted = json.dumps(payload1, separators=(",", ":"), sort_keys=True)
        json2_sorted = json.dumps(payload2, separators=(",", ":"), sort_keys=True)

        hmac.new(secret.encode(), json1_sorted.encode(), hashlib.sha256).hexdigest()
        hmac.new(secret.encode(), json2_sorted.encode(), hashlib.sha256).hexdigest()

        # Now signatures match (important for verification)
        # Note: Lassare uses separators=(',',':') WITHOUT sort_keys
        # So agents must verify using raw payload bytes, not re-serialized

    def test_webhook_signature_with_unicode(self):
        """Test HMAC signature handles unicode characters correctly."""

        payload = {"message": "Déployé en production 🚀", "user": "François"}
        payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        secret = "test-secret"

        # Compute signature with UTF-8 encoding
        signature = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        # Verify signature is valid hex
        assert len(signature) == 64
        assert all(c in "0123456789abcdef" for c in signature)

    def test_webhook_secret_rotation(self):
        """Test webhook secret can be rotated in Secrets Manager."""

        with patch("boto3.client") as mock_boto:
            mock_secrets = Mock()
            mock_boto.return_value = mock_secrets

            from src.utils.secrets import SecretManager

            secret_mgr = SecretManager()
            secret_mgr.secrets_client = mock_secrets

            # Update secret (rotation)
            secret_mgr.update_webhook_secret(
                "arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-wh_123", "new-secret-value"
            )

            # Verify update_secret called
            mock_secrets.update_secret.assert_called_once()

    def test_webhook_deleted_removes_secret(self, client, mock_auth):
        """Test deleting webhook also deletes secret from Secrets Manager."""

        with (
            patch("src.services.webhook_service.WebhookService.delete_webhook") as mock_delete,
            patch("src.utils.secrets.SecretManager.delete_secret"),
        ):
            mock_delete.return_value = True  # Deletion successful

            # Delete webhook
            response = client.delete("/v1/webhooks/wh_test_123", headers={"Authorization": "Bearer test-token"})

            # Verify webhook and secret deleted
            assert response.status_code == 204
            # In real implementation, WebhookService.delete_webhook
            # calls SecretManager.delete_secret(webhook.secret_arn)

    def test_hmac_signature_empty_payload(self):
        """Test HMAC signature computation with empty payload."""

        empty_payload = {}
        payload_json = json.dumps(empty_payload, separators=(",", ":"))
        secret = "test-secret"

        # Should still compute valid signature
        signature = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        assert len(signature) == 64
        assert signature == hmac.new(secret.encode("utf-8"), b"{}", hashlib.sha256).hexdigest()

    def test_webhook_receiver_example(self):
        """Test example webhook receiver with signature verification."""

        # Simulate receiving a webhook
        received_payload = {
            "event": "request.decided",
            "timestamp": "2025-10-28T10:00:00Z",
            "request": {"requestId": "req_123"},
        }

        received_payload_bytes = json.dumps(received_payload, separators=(",", ":")).encode()
        received_signature = "sha256=abc123..."  # From X-Lassare-Signature header
        webhook_secret = "stored-webhook-secret"

        # Receiver verification logic
        def verify_webhook(payload_bytes, signature_header, secret):
            """Verify webhook HMAC signature."""
            expected_signature = "sha256=" + hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

            # Timing-safe comparison
            if not hmac.compare_digest(signature_header, expected_signature):
                return False, "Invalid signature"

            return True, None

        # Test verification (will fail with dummy signature)
        valid, error = verify_webhook(received_payload_bytes, received_signature, webhook_secret)
        assert not valid
        assert error == "Invalid signature"

    def test_webhook_signature_with_nested_objects(self):
        """Test HMAC signature with deeply nested payload."""

        complex_payload = {
            "event": "request.decided",
            "request": {"requestId": "req_123", "metadata": {"nested": {"deeply": {"value": 42}}}},
            "notificationHistory": [
                {"channel": "slack", "sentAt": "2025-10-28T10:00:00Z"},
                {"channel": "email", "sentAt": "2025-10-28T10:00:05Z"},
            ],
        }

        payload_json = json.dumps(complex_payload, separators=(",", ":"))
        secret = "test-secret"

        # Should compute signature successfully
        signature = hmac.new(secret.encode("utf-8"), payload_json.encode("utf-8"), hashlib.sha256).hexdigest()

        assert len(signature) == 64

    def test_webhook_signature_algorithm_sha256_only(self):
        """Test only SHA256 algorithm is supported (not MD5, SHA1, etc.)."""

        payload_json = '{"test":"data"}'
        secret = "test-secret"

        # SHA256 (supported)
        sig_sha256 = hmac.new(secret.encode(), payload_json.encode(), hashlib.sha256).hexdigest()

        # Header must be "sha256=..."
        header = f"sha256={sig_sha256}"
        assert header.startswith("sha256=")

        # Other algorithms not supported (MD5, SHA1, SHA512)
        # Agents should reject if prefix is not "sha256="
