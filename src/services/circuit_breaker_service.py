"""
Circuit Breaker Service

Circuit breaker pattern for webhooks.
Store circuit breaker events for customer visibility.

Provides:
- Circuit state management (CLOSED/OPEN/HALF_OPEN)
- State transition logic based on failure thresholds
- Rolling window tracking (last 10 requests)
- 2-minute cooldown for OPEN → HALF_OPEN transition
- Event recording for customer visibility in Portal

Production Readiness
Webhook circuit breaker
"""

import logging
from datetime import UTC, datetime, timedelta

from src.models.circuit_breaker_event import create_circuit_breaker_event
from src.models.webhook import CircuitState, WebhookCircuitState
from src.repositories.circuit_breaker_event_repo import (
    CircuitBreakerEventRepository,
    get_circuit_breaker_event_repo,
)
from src.repositories.webhook_repo import WebhookCircuitStateRepository
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class CircuitBreakerService:
    """
    Service for webhook circuit breaker management.

    Implements circuit breaker pattern:
    - CLOSED → OPEN: 5 consecutive failures OR 80% failure rate over last 10 requests
    - OPEN → HALF_OPEN: After 2-minute cooldown
    - HALF_OPEN → CLOSED: After 1 successful test delivery
    """

    # Circuit breaker thresholds
    CONSECUTIVE_FAILURE_THRESHOLD = 5
    FAILURE_RATE_THRESHOLD = 0.8  # 80%
    ROLLING_WINDOW_SIZE = 10
    COOLDOWN_MINUTES = 2

    def __init__(
        self,
        circuit_repo: WebhookCircuitStateRepository | None = None,
        event_repo: CircuitBreakerEventRepository | None = None,
    ):
        """Initialize circuit breaker service with event recording."""
        self.circuit_repo = circuit_repo or WebhookCircuitStateRepository()
        self.event_repo = event_repo or get_circuit_breaker_event_repo()

    def check_circuit_state(self, webhook_id: str) -> CircuitState:
        """
        Check current circuit state for webhook.

        If circuit is OPEN and cooldown period elapsed, transition to HALF_OPEN.

        Args:
            webhook_id: Webhook ID

        Returns:
            Current CircuitState (may trigger OPEN → HALF_OPEN transition)
        """
        circuit_state = self.circuit_repo.get(webhook_id)

        # Check if OPEN circuit should transition to HALF_OPEN
        if circuit_state.circuit_state == CircuitState.OPEN:
            if self._should_transition_to_half_open(circuit_state):
                circuit_state = self.transition_to_half_open(webhook_id)

        return circuit_state.circuit_state

    def record_success(self, webhook_id: str) -> CircuitState:
        """
        Record successful delivery and update circuit state.

        State transitions:
        - CLOSED: Reset consecutive failure count
        - HALF_OPEN → CLOSED: Test delivery succeeded
        - OPEN: No change (shouldn't happen)

        Args:
            webhook_id: Webhook ID

        Returns:
            Updated CircuitState
        """
        circuit_state = self.circuit_repo.get(webhook_id)

        # Update rolling window
        circuit_state.rolling_window.append("success")
        if len(circuit_state.rolling_window) > self.ROLLING_WINDOW_SIZE:
            circuit_state.rolling_window.pop(0)

        # Update counters
        circuit_state.total_requests = len(circuit_state.rolling_window)
        circuit_state.failed_requests = circuit_state.rolling_window.count("failure")

        # Reset consecutive failure count
        circuit_state.failure_count = 0

        # State transition: HALF_OPEN → CLOSED
        if circuit_state.circuit_state == CircuitState.HALF_OPEN:
            previous_state = circuit_state.circuit_state.value
            circuit_state.circuit_state = CircuitState.CLOSED
            circuit_state.last_state_change = datetime.now(UTC).isoformat()

            logger.info(
                f"Circuit breaker HALF_OPEN → CLOSED for webhook {webhook_id}", extra={"webhook_id": webhook_id}
            )

            # Record event for customer visibility
            event = create_circuit_breaker_event(
                webhook_id=webhook_id,
                event_type="closed",
                previous_state=previous_state,
                new_state="closed",
                reason="Test delivery succeeded - circuit recovered",
                failure_count=0,
            )
            self.event_repo.save(event)

            # Emit CloudWatch metric
            metrics.put_metric("webhook.circuit_state", 0)  # CLOSED=0

        # Save state
        self.circuit_repo.update(circuit_state)

        return circuit_state.circuit_state

    def record_failure(self, webhook_id: str) -> CircuitState:
        """
        Record failed delivery and check thresholds.

        Checks thresholds:
        - 5 consecutive failures → CLOSED → OPEN
        - 80% failure rate over last 10 requests → CLOSED → OPEN

        Args:
            webhook_id: Webhook ID

        Returns:
            Updated CircuitState (may trigger CLOSED → OPEN transition)
        """
        circuit_state = self.circuit_repo.get(webhook_id)

        # Update rolling window
        circuit_state.rolling_window.append("failure")
        if len(circuit_state.rolling_window) > self.ROLLING_WINDOW_SIZE:
            circuit_state.rolling_window.pop(0)

        # Update counters
        circuit_state.total_requests = len(circuit_state.rolling_window)
        circuit_state.failed_requests = circuit_state.rolling_window.count("failure")
        circuit_state.failure_count += 1
        circuit_state.last_failure_time = datetime.now(UTC).isoformat()

        # Check thresholds for CLOSED → OPEN transition
        if circuit_state.circuit_state == CircuitState.CLOSED:
            should_open, open_reason = self._check_failure_thresholds(circuit_state)

            if should_open:
                failure_rate = (
                    circuit_state.failed_requests / circuit_state.total_requests
                    if circuit_state.total_requests > 0
                    else 0
                )
                circuit_state.circuit_state = CircuitState.OPEN
                circuit_state.last_state_change = datetime.now(UTC).isoformat()

                logger.error(
                    f"Circuit breaker CLOSED → OPEN for webhook {webhook_id}",
                    extra={
                        "webhook_id": webhook_id,
                        "consecutive_failures": circuit_state.failure_count,
                        "failure_rate": failure_rate,
                    },
                )

                # Record event for customer visibility
                event = create_circuit_breaker_event(
                    webhook_id=webhook_id,
                    event_type="opened",
                    previous_state="closed",
                    new_state="open",
                    reason=open_reason,
                    failure_count=circuit_state.failure_count,
                    failure_rate=failure_rate if failure_rate > 0 else None,
                )
                self.event_repo.save(event)

                # Emit CloudWatch metric
                metrics.put_metric("webhook.circuit_state", 2)  # OPEN=2

        # HALF_OPEN → OPEN (test failed)
        elif circuit_state.circuit_state == CircuitState.HALF_OPEN:
            circuit_state.circuit_state = CircuitState.OPEN
            circuit_state.last_state_change = datetime.now(UTC).isoformat()

            logger.warning(
                f"Circuit breaker HALF_OPEN → OPEN for webhook {webhook_id} (test failed)",
                extra={"webhook_id": webhook_id},
            )

            # Record event for customer visibility
            event = create_circuit_breaker_event(
                webhook_id=webhook_id,
                event_type="opened",
                previous_state="half_open",
                new_state="open",
                reason="Test delivery failed - circuit reopened",
                failure_count=circuit_state.failure_count,
            )
            self.event_repo.save(event)

            # Emit CloudWatch metric
            metrics.put_metric("webhook.circuit_state", 2)  # OPEN=2

        # Save state
        self.circuit_repo.update(circuit_state)

        return circuit_state.circuit_state

    def transition_to_half_open(self, webhook_id: str) -> WebhookCircuitState:
        """
        Manually transition circuit from OPEN to HALF_OPEN.

        Called automatically after 2-minute cooldown or manually by admin.

        Args:
            webhook_id: Webhook ID

        Returns:
            Updated WebhookCircuitState
        """
        circuit_state = self.circuit_repo.get(webhook_id)

        if circuit_state.circuit_state == CircuitState.OPEN:
            circuit_state.circuit_state = CircuitState.HALF_OPEN
            circuit_state.last_state_change = datetime.now(UTC).isoformat()

            logger.info(f"Circuit breaker OPEN → HALF_OPEN for webhook {webhook_id}", extra={"webhook_id": webhook_id})

            # Record event for customer visibility
            event = create_circuit_breaker_event(
                webhook_id=webhook_id,
                event_type="half_open",
                previous_state="open",
                new_state="half_open",
                reason=f"Cooldown period elapsed ({self.COOLDOWN_MINUTES} min) - testing delivery",
                failure_count=circuit_state.failure_count,
            )
            self.event_repo.save(event)

            # Emit CloudWatch metric
            metrics.put_metric("webhook.circuit_state", 1)  # HALF_OPEN=1

            # Save state
            self.circuit_repo.update(circuit_state)

        return circuit_state

    def reset_circuit(self, webhook_id: str) -> CircuitState:
        """
        Manually reset circuit to CLOSED state (admin override).

        Used by admin API: PUT /v1/webhooks/{id}/circuit

        Args:
            webhook_id: Webhook ID

        Returns:
            CLOSED state
        """
        # Get previous state for event recording
        old_state = self.circuit_repo.get(webhook_id)
        previous_state = old_state.circuit_state.value if old_state else "unknown"

        circuit_state = WebhookCircuitState(
            webhookId=webhook_id,
            circuitState=CircuitState.CLOSED,
            lastStateChange=datetime.now(UTC).isoformat(),
            failureCount=0,
            totalRequests=0,
            failedRequests=0,
            rollingWindow=[],
        )

        self.circuit_repo.update(circuit_state)

        logger.info(
            f"Circuit breaker manually reset to CLOSED for webhook {webhook_id}", extra={"webhook_id": webhook_id}
        )

        # Record event for customer visibility
        event = create_circuit_breaker_event(
            webhook_id=webhook_id,
            event_type="reset",
            previous_state=previous_state,
            new_state="closed",
            reason="Manually reset by administrator",
            failure_count=0,
        )
        self.event_repo.save(event)

        # Emit CloudWatch metric
        metrics.put_metric("webhook.circuit_state", 0)  # CLOSED=0

        return CircuitState.CLOSED

    # Private helper methods

    def _check_failure_thresholds(self, circuit_state: WebhookCircuitState) -> tuple[bool, str]:
        """
        Check if failure thresholds exceeded.

        CLOSED → OPEN if:
        - 5 consecutive failures, OR
        - 80% failure rate over last 10 requests

        Args:
            circuit_state: Current circuit state

        Returns:
            Tuple of (threshold_exceeded, reason_message)
        """
        # Threshold 1: Consecutive failures
        if circuit_state.failure_count >= self.CONSECUTIVE_FAILURE_THRESHOLD:
            reason = f"{circuit_state.failure_count} consecutive failures exceeded threshold ({self.CONSECUTIVE_FAILURE_THRESHOLD})"
            logger.warning(
                f"Consecutive failure threshold exceeded: {circuit_state.failure_count}",
                extra={"webhook_id": circuit_state.webhook_id},
            )
            return True, reason

        # Threshold 2: Failure rate (only if we have enough data)
        if circuit_state.total_requests >= self.ROLLING_WINDOW_SIZE:
            failure_rate = circuit_state.failed_requests / circuit_state.total_requests

            if failure_rate >= self.FAILURE_RATE_THRESHOLD:
                reason = f"Failure rate {failure_rate:.0%} exceeded threshold ({self.FAILURE_RATE_THRESHOLD:.0%}) over last {self.ROLLING_WINDOW_SIZE} requests"
                logger.warning(
                    f"Failure rate threshold exceeded: {failure_rate:.2%}",
                    extra={"webhook_id": circuit_state.webhook_id, "failure_rate": failure_rate},
                )
                return True, reason

        return False, ""

    def _should_transition_to_half_open(self, circuit_state: WebhookCircuitState) -> bool:
        """
        Check if OPEN circuit should transition to HALF_OPEN.

        After 2-minute cooldown.

        Args:
            circuit_state: Current circuit state (OPEN)

        Returns:
            True if cooldown elapsed
        """
        last_change = datetime.fromisoformat(circuit_state.last_state_change)
        now = datetime.now(UTC)
        elapsed = now - last_change

        return elapsed >= timedelta(minutes=self.COOLDOWN_MINUTES)
