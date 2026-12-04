"""
Unit tests for WebhookService.

Tests:
- Webhook registration, delivery, and HMAC signing
- Secret management via AWS Secrets Manager
- Circuit breaker integration
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest
from botocore.exceptions import ClientError

from src.models.webhook import CircuitState, Webhook, WebhookDelivery, WebhookEvent, WebhookStatus
from src.services.webhook_service import WebhookService
from src.utils.exceptions import RepositoryError, ValidationError


@pytest.fixture
def mock_webhook_repo():
    """Mock WebhookRepository."""
    return Mock()


@pytest.fixture
def mock_delivery_repo():
    """Mock WebhookDeliveryRepository."""
    return Mock()


@pytest.fixture
def mock_circuit_breaker():
    """Mock CircuitBreakerService."""
    mock = Mock()
    mock.check_circuit_state.return_value = CircuitState.CLOSED
    mock.record_success.return_value = CircuitState.CLOSED
    mock.record_failure.return_value = CircuitState.CLOSED
    return mock


@pytest.fixture
def mock_secrets_client():
    """Mock AWS Secrets Manager client."""
    mock = Mock()
    mock.create_secret.return_value = {"ARN": "arn:aws:secretsmanager:us-east-1:123456789012:secret:test-secret"}
    mock.get_secret_value.return_value = {"SecretString": "test_secret_value"}
    return mock


@pytest.fixture
def webhook_service(mock_webhook_repo, mock_delivery_repo, mock_circuit_breaker, mock_secrets_client):
    """Create WebhookService with mocked dependencies."""
    with patch("boto3.client", return_value=mock_secrets_client):
        service = WebhookService(
            webhook_repo=mock_webhook_repo,
            delivery_repo=mock_delivery_repo,
            circuit_breaker_service=mock_circuit_breaker,
        )
        service.secrets_client = mock_secrets_client
        return service


@pytest.fixture
def sample_webhook():
    """Sample Webhook model."""
    return Webhook(
        webhookId="wh_test123",
        companyId="comp_123",
        targetUrl="https://example.com/webhook",
        events=[WebhookEvent.REQUEST_DECIDED, WebhookEvent.REQUEST_EXPIRED],
        secretArn="arn:aws:secretsmanager:us-east-1:123456789012:secret:test-secret",
        active=True,
        createdAt=datetime.now(UTC).isoformat(),
        createdBy="user_123",
        failureCount=0,
    )


class TestWebhookRegistration:
    """Test webhook registration."""

    def test_register_webhook_success(self, webhook_service, mock_webhook_repo, mock_secrets_client):
        """Test successful webhook registration."""
        mock_webhook_repo.create.return_value = Webhook(
            webhookId="wh_test",
            companyId="comp_123",
            targetUrl="https://example.com/webhook",
            events=[WebhookEvent.REQUEST_DECIDED],
            secretArn="arn:aws:secretsmanager:test",
            active=True,
            createdAt=datetime.now(UTC).isoformat(),
            createdBy="user_123",
        )

        webhook = webhook_service.register_webhook(
            company_id="comp_123",
            target_url="https://example.com/webhook",
            events=[WebhookEvent.REQUEST_DECIDED],
            created_by="user_123",
            description="Test webhook",
        )

        # Verify secret was stored
        mock_secrets_client.create_secret.assert_called_once()
        assert "lassare/webhook/" in mock_secrets_client.create_secret.call_args[1]["Name"]

        # Verify webhook was created
        mock_webhook_repo.create.assert_called_once()

        assert webhook.company_id == "comp_123"
        assert webhook.target_url == "https://example.com/webhook"

    def test_register_webhook_non_https_url(self, webhook_service):
        """Test validation error for non-HTTPS URL."""
        with pytest.raises(ValidationError, match="must use HTTPS"):
            webhook_service.register_webhook(
                company_id="comp_123",
                target_url="http://example.com/webhook",  # HTTP not HTTPS
                events=[WebhookEvent.REQUEST_DECIDED],
                created_by="user_123",
            )

    def test_register_webhook_empty_events(self, webhook_service):
        """Test validation error for empty events list."""
        with pytest.raises(ValidationError, match="At least one event subscription required"):
            webhook_service.register_webhook(
                company_id="comp_123",
                target_url="https://example.com/webhook",
                events=[],  # Empty events
                created_by="user_123",
            )

    def test_register_webhook_cleanup_on_failure(self, webhook_service, mock_webhook_repo, mock_secrets_client):
        """Test secret cleanup when webhook creation fails."""
        # Simulate webhook creation failure
        mock_webhook_repo.create.side_effect = Exception("Database error")

        with pytest.raises(RepositoryError):
            webhook_service.register_webhook(
                company_id="comp_123",
                target_url="https://example.com/webhook",
                events=[WebhookEvent.REQUEST_DECIDED],
                created_by="user_123",
            )

        # Verify secret was deleted (cleanup)
        mock_secrets_client.delete_secret.assert_called_once()


class TestSecretGeneration:
    """Test secret generation and storage."""

    def test_generate_webhook_secret(self, webhook_service):
        """Test webhook secret generation."""
        secret = webhook_service._generate_webhook_secret()

        # Should be 64 characters (32 bytes hex-encoded)
        assert len(secret) == 64
        assert all(c in "0123456789abcdef" for c in secret)

    def test_store_secret_in_secrets_manager(self, webhook_service, mock_secrets_client):
        """Test secret storage in Secrets Manager."""
        secret_arn = webhook_service._store_secret_in_secrets_manager(
            webhook_id="wh_test", secret_value="test_secret_123", company_id="comp_123"
        )

        mock_secrets_client.create_secret.assert_called_once()
        call_args = mock_secrets_client.create_secret.call_args[1]

        assert call_args["Name"] == "lassare/webhook/wh_test"
        assert call_args["SecretString"] == "test_secret_123"
        assert secret_arn.startswith("arn:aws:secretsmanager")

    def test_retrieve_secret(self, webhook_service, mock_secrets_client):
        """Test secret retrieval from Secrets Manager."""
        mock_secrets_client.get_secret_value.return_value = {"SecretString": "my_secret_value"}

        secret = webhook_service._retrieve_secret("arn:aws:secretsmanager:test")

        assert secret == "my_secret_value"
        mock_secrets_client.get_secret_value.assert_called_once()

    def test_delete_secret(self, webhook_service, mock_secrets_client):
        """Test secret deletion from Secrets Manager."""
        webhook_service._delete_secret("arn:aws:secretsmanager:test")

        mock_secrets_client.delete_secret.assert_called_once_with(
            SecretId="arn:aws:secretsmanager:test", ForceDeleteWithoutRecovery=True
        )


class TestSignatureComputation:
    """Test HMAC signature computation."""

    def test_compute_signature(self, webhook_service):
        """Test HMAC-SHA256 signature computation."""
        payload = '{"event":"test"}'
        secret = "my_secret_key"

        signature = webhook_service._compute_signature(payload, secret)

        # Compute expected signature
        expected_signature = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()

        assert signature == expected_signature

    def test_compute_signature_consistency(self, webhook_service):
        """Test signature is consistent for same input."""
        payload = '{"event":"test","data":"value"}'
        secret = "secret123"

        signature1 = webhook_service._compute_signature(payload, secret)
        signature2 = webhook_service._compute_signature(payload, secret)

        assert signature1 == signature2


class TestWebhookDelivery:
    """Test webhook delivery."""

    def test_deliver_event_success(self, webhook_service, sample_webhook, mock_delivery_repo, mock_secrets_client):
        """Test successful webhook delivery."""
        mock_secrets_client.get_secret_value.return_value = {"SecretString": "test_secret"}

        payload = {"requestId": "req_123", "status": "approved"}

        with patch("requests.post") as mock_post:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.text = '{"success":true}'
            mock_post.return_value = mock_response

            webhook_service.deliver_event(
                webhook=sample_webhook, event_type=WebhookEvent.REQUEST_DECIDED, request_id="req_123", payload=payload
            )

            # Verify HTTP POST was made
            mock_post.assert_called_once()
            call_args = mock_post.call_args

            # Verify signature header
            assert "X-Lassare-Signature" in call_args[1]["headers"]
            assert call_args[1]["headers"]["X-Lassare-Signature"].startswith("sha256=")

            # Verify payload
            assert call_args[1]["data"] == json.dumps(payload, separators=(",", ":"))

    def test_deliver_event_inactive_webhook(self, webhook_service, sample_webhook):
        """Test delivery blocked for inactive webhook."""
        sample_webhook.active = False

        with pytest.raises(ValidationError, match="inactive"):
            webhook_service.deliver_event(
                webhook=sample_webhook, event_type=WebhookEvent.REQUEST_DECIDED, request_id="req_123", payload={}
            )

    def test_deliver_event_circuit_open(self, webhook_service, sample_webhook, mock_circuit_breaker):
        """Test delivery blocked when circuit breaker is OPEN."""
        mock_circuit_breaker.check_circuit_state.return_value = CircuitState.OPEN

        with pytest.raises(ValidationError, match="circuit breaker OPEN"):
            webhook_service.deliver_event(
                webhook=sample_webhook, event_type=WebhookEvent.REQUEST_DECIDED, request_id="req_123", payload={}
            )

    def test_deliver_event_not_subscribed(self, webhook_service, sample_webhook, mock_secrets_client):
        """Test delivery skipped when webhook not subscribed to event."""
        # Webhook is only subscribed to REQUEST_DECIDED and REQUEST_EXPIRED
        result = webhook_service.deliver_event(
            webhook=sample_webhook,
            event_type=WebhookEvent.REQUEST_ESCALATED,  # Not subscribed
            request_id="req_123",
            payload={},
        )

        # Should return None (skipped)
        assert result is None

    def test_deliver_event_timeout(self, webhook_service, sample_webhook, mock_delivery_repo, mock_secrets_client):
        """Test webhook delivery timeout handling."""
        mock_secrets_client.get_secret_value.return_value = {"SecretString": "test_secret"}

        with patch("requests.post") as mock_post:
            mock_post.side_effect = Exception("Timeout")

            webhook_service.deliver_event(
                webhook=sample_webhook, event_type=WebhookEvent.REQUEST_DECIDED, request_id="req_123", payload={}
            )

            # Delivery should be created even on failure
            assert mock_delivery_repo.create.called

    def test_send_webhook_http_error(self, webhook_service):
        """Test webhook delivery with HTTP error response."""
        with patch("requests.post") as mock_post:
            mock_response = Mock()
            mock_response.status_code = 500
            mock_response.text = "Internal Server Error"
            mock_post.return_value = mock_response

            result = webhook_service._send_webhook(
                target_url="https://example.com/webhook", payload={"test": "data"}, secret="test_secret"
            )

            assert result["success"] is False
            assert result["status_code"] == 500


class TestWebhookManagement:
    """Test webhook management operations."""

    def test_list_webhooks(self, webhook_service, mock_webhook_repo, sample_webhook):
        """Test listing webhooks by company."""
        mock_webhook_repo.list_by_company.return_value = [sample_webhook]

        webhooks = webhook_service.list_webhooks("comp_123")

        assert len(webhooks) == 1
        assert webhooks[0].webhook_id == "wh_test123"
        mock_webhook_repo.list_by_company.assert_called_once_with("comp_123")

    def test_delete_webhook(self, webhook_service, mock_webhook_repo, mock_secrets_client, sample_webhook):
        """Test webhook deletion."""
        mock_webhook_repo.get.return_value = sample_webhook
        mock_webhook_repo.delete.return_value = True

        result = webhook_service.delete_webhook("wh_test123", "comp_123")

        assert result is True

        # Verify secret was deleted
        mock_secrets_client.delete_secret.assert_called_once()

        # Verify webhook was deleted
        mock_webhook_repo.delete.assert_called_once_with("wh_test123", "comp_123")

    def test_delete_webhook_not_found(self, webhook_service, mock_webhook_repo):
        """Test deleting non-existent webhook."""
        mock_webhook_repo.get.return_value = None

        result = webhook_service.delete_webhook("wh_nonexistent", "comp_123")

        assert result is False


class TestDeliveryStatusUpdates:
    """Test delivery status update methods."""

    def test_mark_delivery_success(
        self, webhook_service, sample_webhook, mock_delivery_repo, mock_webhook_repo, mock_circuit_breaker
    ):
        """Test marking delivery as successful."""
        delivery = WebhookDelivery(
            deliveryId="del_123",
            webhookId=sample_webhook.webhook_id,
            requestId="req_123",
            eventType=WebhookEvent.REQUEST_DECIDED,
            payload={},
            status=WebhookStatus.PENDING,
            attemptCount=1,
            createdAt=datetime.now(UTC).isoformat(),
        )

        webhook_service._mark_delivery_success(
            delivery=delivery,
            webhook=sample_webhook,
            response_code=200,
            response_body='{"success":true}',
            latency_ms=250.0,
        )

        # Verify delivery status updated
        mock_delivery_repo.update_status.assert_called_once()

        # Verify webhook last delivery updated
        mock_webhook_repo.update_last_delivery.assert_called_once()

        # Verify circuit breaker recorded success
        mock_circuit_breaker.record_success.assert_called_once()

    def test_mark_delivery_failed(self, webhook_service, sample_webhook, mock_delivery_repo, mock_circuit_breaker):
        """Test marking delivery as failed."""
        delivery = WebhookDelivery(
            deliveryId="del_123",
            webhookId=sample_webhook.webhook_id,
            requestId="req_123",
            eventType=WebhookEvent.REQUEST_DECIDED,
            payload={},
            status=WebhookStatus.PENDING,
            attemptCount=1,
            createdAt=datetime.now(UTC).isoformat(),
        )

        webhook_service._mark_delivery_failed(
            delivery=delivery, webhook=sample_webhook, response_code=500, error_message="Internal Server Error"
        )

        # Verify delivery status updated to FAILED
        mock_delivery_repo.update_status.assert_called_once()
        call_args = mock_delivery_repo.update_status.call_args[1]
        assert call_args["status"] == WebhookStatus.FAILED

        # Verify circuit breaker recorded failure
        mock_circuit_breaker.record_failure.assert_called_once()


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_secrets_manager_error(self, webhook_service, mock_secrets_client):
        """Test handling of Secrets Manager errors."""
        mock_secrets_client.create_secret.side_effect = ClientError(
            {"Error": {"Code": "InternalError", "Message": "Service unavailable"}}, "CreateSecret"
        )

        with pytest.raises(ClientError):
            webhook_service._store_secret_in_secrets_manager(
                webhook_id="wh_test", secret_value="secret", company_id="comp_123"
            )

    def test_signature_with_special_characters(self, webhook_service):
        """Test signature computation with special characters in payload."""
        payload = '{"message":"Test with émojis 🎉 and ñoñó"}'
        secret = "my_secret"

        # Should not raise exception
        signature = webhook_service._compute_signature(payload, secret)
        assert len(signature) == 64  # SHA256 hex is 64 chars

    def test_delivery_with_retry_service(
        self, webhook_service, sample_webhook, mock_delivery_repo, mock_secrets_client
    ):
        """Test delivery failure with retry service available."""
        mock_retry_service = Mock()
        mock_retry_service.schedule_retry.return_value = True
        webhook_service.retry_service = mock_retry_service

        mock_secrets_client.get_secret_value.return_value = {"SecretString": "test_secret"}

        with patch("requests.post") as mock_post:
            mock_post.side_effect = Exception("Connection error")

            webhook_service.deliver_event(
                webhook=sample_webhook, event_type=WebhookEvent.REQUEST_DECIDED, request_id="req_123", payload={}
            )

            # Verify retry was scheduled
            assert mock_retry_service.schedule_retry.called


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
