"""
Integration test for webhook retry logic

Tests:
- Webhook retry logic with exponential backoff

Flow:
1. Webhook delivery fails (500, timeout, network error)
2. System enqueues retry with exponential backoff (5s, 15s, 45s)
3. After 3 failures, message moves to DLQ
4. Circuit breaker opens after 5 consecutive failures
5. Successful delivery resets failure count and circuit breaker
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.models.webhook import CircuitState, WebhookEvent, WebhookStatus


class TestWebhookRetries:
    """Integration test for webhook retry mechanism."""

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

    def test_exponential_backoff_timing(self):
        """Test retry delays follow exponential backoff: 5s, 15s, 45s."""

        from src.services.webhook_retry_service import WebhookRetryService

        retry_service = WebhookRetryService()

        # Verify backoff calculation
        assert retry_service._calculate_backoff_delay(1) == 5  # 5 * 3^0 = 5s
        assert retry_service._calculate_backoff_delay(2) == 15  # 5 * 3^1 = 15s
        assert retry_service._calculate_backoff_delay(3) == 45  # 5 * 3^2 = 45s

    def test_max_retry_attempts(self):
        """Test webhook moves to DLQ after 3 failed attempts."""

        with patch("boto3.client") as mock_boto:
            mock_sqs = Mock()
            mock_boto.return_value = mock_sqs

            from src.services.webhook_retry_service import WebhookRetryService

            retry_service = WebhookRetryService()
            retry_service.sqs_client = mock_sqs

            # Mock delivery attempts
            delivery_record = Mock(
                delivery_id="del_123",
                webhook_id="wh_456",
                request_id="req_789",
                event_type=WebhookEvent.REQUEST_DECIDED,
                attempt_count=3,  # Already failed 3 times
                status=WebhookStatus.FAILED,
                payload={"test": "data"},
            )

            # Attempt 4th retry (should go to DLQ)
            with patch.object(retry_service, "_send_to_dlq") as mock_dlq:
                retry_service.handle_failed_delivery(delivery_record)

                # Verify moved to DLQ
                mock_dlq.assert_called_once()

    def test_retry_preserves_payload(self):
        """Test retry messages preserve original payload."""

        with patch("boto3.client") as mock_boto:
            mock_sqs = Mock()
            mock_boto.return_value = mock_sqs

            from src.services.webhook_retry_service import WebhookRetryService

            retry_service = WebhookRetryService()
            retry_service.sqs_client = mock_sqs

            original_payload = {"event": "request.decided", "request": {"requestId": "req_123"}, "decision": "approve"}

            delivery_record = Mock(
                delivery_id="del_123", webhook_id="wh_456", attempt_count=1, payload=original_payload
            )

            # Enqueue retry
            with patch.object(retry_service, "_enqueue_retry") as mock_enqueue:
                retry_service.handle_failed_delivery(delivery_record)

                # Verify payload preserved in retry
                mock_enqueue.assert_called_once()
                call_args = mock_enqueue.call_args
                retry_payload = call_args[0][0]
                assert retry_payload == original_payload

    def test_circuit_breaker_opens_after_5_failures(self):
        """Test circuit breaker opens after 5 consecutive failures."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update") as mock_update,
        ):
            # Mock circuit state with 4 failures already
            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.CLOSED,
                failureCount=4,
                lastFailureTime="2025-10-28T10:00:00Z",
                lastStateChange="2025-10-28T09:00:00Z",
                totalRequests=5,
                failedRequests=4,
                rollingWindow=["failure", "failure", "failure", "failure", "success"],
            )
            mock_get.return_value = circuit_state

            # Record 5th consecutive failure
            result_state = circuit_service.record_failure("wh_test")

            # Verify circuit opened
            assert result_state == CircuitState.OPEN
            mock_update.assert_called_once()
            updated_state = mock_update.call_args[0][0]
            assert updated_state.circuit_state == CircuitState.OPEN
            assert updated_state.failure_count == 5

    def test_circuit_breaker_opens_on_80_percent_failure_rate(self):
        """Test circuit breaker opens when failure rate exceeds 80%."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update"),
        ):
            # Mock circuit state with 80% failure rate over 10 requests
            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.CLOSED,
                failureCount=3,
                lastFailureTime="2025-10-28T10:00:00Z",
                lastStateChange="2025-10-28T09:00:00Z",
                totalRequests=10,
                failedRequests=8,  # 80% failure rate
                rollingWindow=["failure"] * 8 + ["success"] * 2,
            )
            mock_get.return_value = circuit_state

            # Record one more failure (9/10 = 90%)
            result_state = circuit_service.record_failure("wh_test")

            # Verify circuit opened due to failure rate
            assert result_state == CircuitState.OPEN

    def test_circuit_breaker_half_open_after_cooldown(self):
        """Test circuit transitions to HALF_OPEN after 2-minute cooldown."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update") as mock_update,
        ):
            # Mock circuit in OPEN state for >2 minutes
            now = datetime.now(UTC)
            cooldown_elapsed = now - timedelta(minutes=3)

            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.OPEN,
                failureCount=5,
                lastFailureTime=cooldown_elapsed.isoformat(),
                lastStateChange=cooldown_elapsed.isoformat(),
                totalRequests=5,
                failedRequests=5,
                rollingWindow=["failure"] * 5,
            )
            mock_get.return_value = circuit_state

            # Check circuit state (should auto-transition to HALF_OPEN)
            result_state = circuit_service.check_circuit_state("wh_test")

            # Verify transition to HALF_OPEN
            assert result_state == CircuitState.HALF_OPEN
            mock_update.assert_called_once()
            updated_state = mock_update.call_args[0][0]
            assert updated_state.circuit_state == CircuitState.HALF_OPEN

    def test_circuit_breaker_closes_after_successful_test(self):
        """Test circuit closes after successful delivery in HALF_OPEN state."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update") as mock_update,
        ):
            # Mock circuit in HALF_OPEN state
            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.HALF_OPEN,
                failureCount=5,
                lastFailureTime="2025-10-28T10:00:00Z",
                lastStateChange="2025-10-28T10:02:00Z",
                totalRequests=5,
                failedRequests=5,
                rollingWindow=["failure"] * 5,
            )
            mock_get.return_value = circuit_state

            # Record successful test delivery
            result_state = circuit_service.record_success("wh_test")

            # Verify circuit closed
            assert result_state == CircuitState.CLOSED
            mock_update.assert_called_once()
            updated_state = mock_update.call_args[0][0]
            assert updated_state.circuit_state == CircuitState.CLOSED
            assert updated_state.failure_count == 0  # Reset

    def test_successful_delivery_resets_failure_count(self):
        """Test successful delivery resets failure count to 0."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update") as mock_update,
        ):
            # Mock circuit with previous failures
            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.CLOSED,
                failureCount=3,
                lastFailureTime="2025-10-28T10:00:00Z",
                lastStateChange="2025-10-28T09:00:00Z",
                totalRequests=5,
                failedRequests=3,
                rollingWindow=["failure", "failure", "failure", "success", "success"],
            )
            mock_get.return_value = circuit_state

            # Record success
            circuit_service.record_success("wh_test")

            # Verify failure count reset
            mock_update.assert_called_once()
            updated_state = mock_update.call_args[0][0]
            assert updated_state.failure_count == 0

    def test_dlq_metric_emission(self):
        """Test DLQ depth metric is emitted to CloudWatch."""

        with patch("boto3.client") as mock_boto:
            mock_sqs = Mock()
            mock_boto.return_value = mock_sqs

            # Mock DLQ depth query
            mock_sqs.get_queue_attributes.return_value = {"Attributes": {"ApproximateNumberOfMessages": "15"}}

            from src.services.webhook_retry_service import WebhookRetryService

            retry_service = WebhookRetryService()
            retry_service.sqs_client = mock_sqs

            with patch("src.utils.observability.get_metrics_service") as mock_metrics:
                mock_metrics_service = Mock()
                mock_metrics.return_value = mock_metrics_service

                # Emit DLQ metric
                retry_service._emit_dlq_metric()

                # Verify metric emitted
                mock_metrics_service.put_metric.assert_called_once_with("webhook.dlq.depth", 15)

    def test_rolling_window_size_limit(self):
        """Test rolling window maintains max size of 10 requests."""

        from src.models.webhook import WebhookCircuitState
        from src.services.circuit_breaker_service import CircuitBreakerService

        circuit_service = CircuitBreakerService()

        with (
            patch.object(circuit_service.circuit_repo, "get") as mock_get,
            patch.object(circuit_service.circuit_repo, "update") as mock_update,
        ):
            # Mock circuit with full rolling window
            circuit_state = WebhookCircuitState(
                webhookId="wh_test",
                circuitState=CircuitState.CLOSED,
                failureCount=0,
                lastFailureTime=None,
                lastStateChange="2025-10-28T09:00:00Z",
                totalRequests=10,
                failedRequests=2,
                rollingWindow=["success"] * 8 + ["failure"] * 2,  # Full window
            )
            mock_get.return_value = circuit_state

            # Record another success
            circuit_service.record_success("wh_test")

            # Verify window size limited to 10
            updated_state = mock_update.call_args[0][0]
            assert len(updated_state.rolling_window) <= 10

    def test_retry_idempotency(self):
        """Test retry messages are idempotent (same delivery_id)."""

        with patch("boto3.client") as mock_boto:
            mock_sqs = Mock()
            mock_boto.return_value = mock_sqs

            from src.services.webhook_retry_service import WebhookRetryService

            retry_service = WebhookRetryService()
            retry_service.sqs_client = mock_sqs

            delivery_record = Mock(
                delivery_id="del_123", webhook_id="wh_456", attempt_count=1, payload={"test": "data"}
            )

            # Enqueue multiple retries with same delivery_id
            with patch.object(retry_service, "_enqueue_retry") as mock_enqueue:
                retry_service.handle_failed_delivery(delivery_record)
                retry_service.handle_failed_delivery(delivery_record)

                # Both retries should use same delivery_id
                assert mock_enqueue.call_count == 2
                call1_id = mock_enqueue.call_args_list[0][0][1]  # delivery_id
                call2_id = mock_enqueue.call_args_list[1][0][1]
                assert call1_id == call2_id == "del_123"

    def test_circuit_breaker_ttl(self):
        """Test circuit state has 24-hour TTL for auto-reset."""

        from src.models.webhook import WebhookCircuitState

        circuit_state = WebhookCircuitState(
            webhookId="wh_test",
            circuitState=CircuitState.CLOSED,
            failureCount=0,
            lastFailureTime=None,
            lastStateChange="2025-10-28T09:00:00Z",
            totalRequests=0,
            failedRequests=0,
            rollingWindow=[],
        )

        # Convert to DynamoDB item
        item = circuit_state.to_dynamodb_item()

        # Verify TTL present and ~24 hours in future
        assert "ttl" in item
        now_timestamp = datetime.now(UTC).timestamp()
        ttl_timestamp = item["ttl"]

        # TTL should be ~24 hours from now (with some tolerance)
        expected_ttl = now_timestamp + (24 * 3600)
        assert abs(ttl_timestamp - expected_ttl) < 60  # Within 1 minute
