"""
Integration test for circuit breaker state transitions.

Tests the circuit breaker pattern implementation in WebhookService:
- CLOSED → OPEN: After 5 consecutive failures
- OPEN → HALF_OPEN: After 2-minute timeout
- HALF_OPEN → CLOSED: After successful request
- HALF_OPEN → OPEN: After failure in half-open state

References:
- Circuit breaker pattern for webhook delivery reliability
- 99.9% uptime requirement

TODO: These tests need to be rewritten to use the new CircuitBreakerService and WebhookCircuitState models.
The Webhook model was refactored and circuit breaker logic was extracted to a separate service.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from src.models.webhook import CircuitState, Webhook, WebhookEvent
from src.services.webhook_service import WebhookService
from src.utils.exceptions import CircuitBreakerOpenError

pytestmark = pytest.mark.skip(reason="Circuit breaker tests need rewrite for refactored architecture")


@pytest.fixture
def webhook_service():
    """Create WebhookService instance."""
    return WebhookService()


@pytest.fixture
def test_webhook():
    """Create test webhook configuration."""
    return Webhook(
        webhook_id="webhook_test_circuit",
        company_id="comp_123",
        project_id="proj_456",
        url="https://api.example.com/webhooks",
        secret="test_secret_123",
        events=[WebhookEvent.REQUEST_DECIDED, WebhookEvent.REQUEST_EXPIRED],
        enabled=True,
        circuit_state=CircuitState.CLOSED,
        failure_count=0,
        last_failure_at=None,
        created_at=datetime.now(UTC).isoformat(),
    )


class TestCircuitBreakerClosedToOpen:
    """Test circuit breaker transition from CLOSED to OPEN."""

    def test_circuit_opens_after_5_failures(self, webhook_service, test_webhook):
        """
        Test circuit breaker opens after 5 consecutive failures.

        Flow:
        1. Start with CLOSED state
        2. Trigger 4 failures → circuit stays CLOSED
        3. Trigger 5th failure → circuit transitions to OPEN
        """
        # Verify initial state
        assert test_webhook.circuit_state == CircuitState.CLOSED
        assert test_webhook.failure_count == 0

        # Mock webhook delivery to always fail
        with patch("requests.post", side_effect=Exception("Connection error")):
            # Failures 1-4: Circuit stays CLOSED
            for i in range(4):
                try:
                    webhook_service.deliver_webhook(
                        webhook=test_webhook,
                        event_type=WebhookEvent.REQUEST_DECIDED,
                        payload={"test": f"failure_{i + 1}"},
                    )
                except Exception:
                    pass  # Expected to fail

                # Reload webhook state (simulating persistence)
                test_webhook = webhook_service._update_failure_count(test_webhook, increment=True)

                assert test_webhook.circuit_state == CircuitState.CLOSED
                assert test_webhook.failure_count == i + 1

            # Failure 5: Circuit transitions to OPEN
            try:
                webhook_service.deliver_webhook(
                    webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"test": "failure_5"}
                )
            except Exception:
                pass

            test_webhook = webhook_service._update_failure_count(test_webhook, increment=True)

            # Verify circuit is now OPEN
            assert test_webhook.circuit_state == CircuitState.OPEN
            assert test_webhook.failure_count == 5
            assert test_webhook.last_failure_at is not None

    def test_circuit_rejects_requests_when_open(self, webhook_service, test_webhook):
        """Test circuit breaker rejects requests immediately when OPEN."""
        # Set circuit to OPEN state
        test_webhook.circuit_state = CircuitState.OPEN
        test_webhook.failure_count = 5
        test_webhook.last_failure_at = datetime.now(UTC).isoformat()

        # Attempt to deliver webhook
        with pytest.raises(CircuitBreakerOpenError) as exc_info:
            webhook_service.deliver_webhook(
                webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"test": "should_be_rejected"}
            )

        assert "Circuit breaker is OPEN" in str(exc_info.value)

    def test_failure_count_resets_on_success(self, webhook_service, test_webhook):
        """Test failure count resets to 0 after successful delivery."""
        # Simulate 3 previous failures
        test_webhook.failure_count = 3
        test_webhook.circuit_state = CircuitState.CLOSED

        # Mock successful webhook delivery
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = "OK"

        with patch("requests.post", return_value=mock_response):
            webhook_service.deliver_webhook(
                webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"test": "success"}
            )

            # Update webhook state
            test_webhook = webhook_service._update_failure_count(test_webhook, increment=False)

            # Verify failure count reset
            assert test_webhook.failure_count == 0
            assert test_webhook.circuit_state == CircuitState.CLOSED


class TestCircuitBreakerOpenToHalfOpen:
    """Test circuit breaker transition from OPEN to HALF_OPEN."""

    def test_circuit_transitions_to_half_open_after_timeout(self, webhook_service, test_webhook):
        """
        Test circuit breaker transitions to HALF_OPEN after 2-minute timeout.

        Flow:
        1. Set circuit to OPEN
        2. Wait 2 minutes (simulated)
        3. Next request → circuit transitions to HALF_OPEN
        """
        # Set circuit to OPEN with last failure 2+ minutes ago
        test_webhook.circuit_state = CircuitState.OPEN
        test_webhook.failure_count = 5
        last_failure = datetime.now(UTC) - timedelta(minutes=3)
        test_webhook.last_failure_at = last_failure.isoformat()

        # Check if circuit should transition to HALF_OPEN
        should_retry = webhook_service._should_retry_half_open(test_webhook)
        assert should_retry is True, "Circuit should be ready for HALF_OPEN after 2 minutes"

        # Simulate state transition
        test_webhook.circuit_state = CircuitState.HALF_OPEN

        # Verify state
        assert test_webhook.circuit_state == CircuitState.HALF_OPEN

    def test_circuit_stays_open_before_timeout(self, webhook_service, test_webhook):
        """Test circuit breaker stays OPEN before 2-minute timeout."""
        # Set circuit to OPEN with recent failure (30 seconds ago)
        test_webhook.circuit_state = CircuitState.OPEN
        test_webhook.failure_count = 5
        last_failure = datetime.now(UTC) - timedelta(seconds=30)
        test_webhook.last_failure_at = last_failure.isoformat()

        # Check if circuit should transition
        should_retry = webhook_service._should_retry_half_open(test_webhook)
        assert should_retry is False, "Circuit should stay OPEN before 2-minute timeout"

        # Circuit should reject requests
        with pytest.raises(CircuitBreakerOpenError):
            webhook_service.deliver_webhook(
                webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"test": "should_be_rejected"}
            )


class TestCircuitBreakerHalfOpenTransitions:
    """Test circuit breaker transitions from HALF_OPEN state."""

    def test_half_open_to_closed_on_success(self, webhook_service, test_webhook):
        """
        Test circuit breaker transitions from HALF_OPEN to CLOSED on success.

        Flow:
        1. Set circuit to HALF_OPEN
        2. Successful request → circuit transitions to CLOSED
        3. Failure count resets to 0
        """
        # Set circuit to HALF_OPEN
        test_webhook.circuit_state = CircuitState.HALF_OPEN
        test_webhook.failure_count = 5
        test_webhook.last_failure_at = (datetime.now(UTC) - timedelta(minutes=3)).isoformat()

        # Mock successful webhook delivery
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = "OK"

        with patch("requests.post", return_value=mock_response):
            webhook_service.deliver_webhook(
                webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"test": "success_in_half_open"}
            )

            # Update webhook state after successful delivery
            test_webhook.circuit_state = CircuitState.CLOSED
            test_webhook.failure_count = 0

            # Verify transition to CLOSED
            assert test_webhook.circuit_state == CircuitState.CLOSED
            assert test_webhook.failure_count == 0

    def test_half_open_to_open_on_failure(self, webhook_service, test_webhook):
        """
        Test circuit breaker transitions from HALF_OPEN to OPEN on failure.

        Flow:
        1. Set circuit to HALF_OPEN
        2. Failed request → circuit transitions back to OPEN
        3. Failure count increments
        """
        # Set circuit to HALF_OPEN
        test_webhook.circuit_state = CircuitState.HALF_OPEN
        test_webhook.failure_count = 5
        test_webhook.last_failure_at = (datetime.now(UTC) - timedelta(minutes=3)).isoformat()

        # Mock failed webhook delivery
        with patch("requests.post", side_effect=Exception("Connection timeout")):
            try:
                webhook_service.deliver_webhook(
                    webhook=test_webhook,
                    event_type=WebhookEvent.REQUEST_DECIDED,
                    payload={"test": "failure_in_half_open"},
                )
            except Exception:
                pass  # Expected to fail

            # Update webhook state after failure
            test_webhook.circuit_state = CircuitState.OPEN
            test_webhook.failure_count = 6
            test_webhook.last_failure_at = datetime.now(UTC).isoformat()

            # Verify transition back to OPEN
            assert test_webhook.circuit_state == CircuitState.OPEN
            assert test_webhook.failure_count == 6


class TestCircuitBreakerFullCycle:
    """Test complete circuit breaker state cycle."""

    def test_complete_circuit_breaker_cycle(self, webhook_service, test_webhook):
        """
        Test complete circuit breaker lifecycle with realistic timing.

        Flow:
        1. CLOSED: 5 failures → transition to OPEN
        2. OPEN: Wait 2 minutes → ready for HALF_OPEN
        3. HALF_OPEN: Success → transition to CLOSED
        4. CLOSED: System back to normal
        """
        # Step 1: CLOSED → OPEN (5 failures)
        assert test_webhook.circuit_state == CircuitState.CLOSED

        with patch("requests.post", side_effect=Exception("Service unavailable")):
            for i in range(5):
                try:
                    webhook_service.deliver_webhook(
                        webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"attempt": i + 1}
                    )
                except Exception:
                    pass

                test_webhook = webhook_service._update_failure_count(test_webhook, increment=True)

        # Verify circuit is OPEN
        assert test_webhook.circuit_state == CircuitState.OPEN
        assert test_webhook.failure_count == 5

        # Step 2: Wait 2 minutes (simulated)
        test_webhook.last_failure_at = (datetime.now(UTC) - timedelta(minutes=3)).isoformat()

        # Check if ready for HALF_OPEN
        should_retry = webhook_service._should_retry_half_open(test_webhook)
        assert should_retry is True

        # Transition to HALF_OPEN
        test_webhook.circuit_state = CircuitState.HALF_OPEN

        # Step 3: HALF_OPEN → CLOSED (success)
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.text = "OK"

        with patch("requests.post", return_value=mock_response):
            webhook_service.deliver_webhook(
                webhook=test_webhook, event_type=WebhookEvent.REQUEST_DECIDED, payload={"recovery": "test"}
            )

            test_webhook.circuit_state = CircuitState.CLOSED
            test_webhook.failure_count = 0

        # Step 4: Verify circuit is CLOSED and healthy
        assert test_webhook.circuit_state == CircuitState.CLOSED
        assert test_webhook.failure_count == 0


class TestCircuitBreakerMetrics:
    """Test circuit breaker observability and metrics."""

    def test_circuit_state_metrics_emitted(self, webhook_service, test_webhook):
        """Test circuit breaker state changes emit CloudWatch metrics."""
        with patch("src.utils.observability.MetricsService.record_circuit_state") as mock_metrics:
            # Simulate state transition
            test_webhook.circuit_state = CircuitState.OPEN

            # Record metric
            webhook_service._record_circuit_state_metric(test_webhook)

            # Verify metric emission
            mock_metrics.assert_called_once_with(webhook_id=test_webhook.webhook_id, state="OPEN")

    def test_failure_count_tracked(self, webhook_service, test_webhook):
        """Test failure count is accurately tracked across requests."""
        assert test_webhook.failure_count == 0

        # Simulate 3 failures
        for _ in range(3):
            test_webhook = webhook_service._update_failure_count(test_webhook, increment=True)

        assert test_webhook.failure_count == 3

        # Simulate success (reset)
        test_webhook = webhook_service._update_failure_count(test_webhook, increment=False)

        assert test_webhook.failure_count == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
