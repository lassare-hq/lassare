"""
Integration Tests for Slack Rate Limiting

Test rate limiting (21 messages in 1 minute → verify 21st queued).

Tests:
- Proactive rate limiting (20 messages/minute)
- Message counter increments
- 21st message gets queued
- Counter auto-expires via TTL
- Reactive rate limiting (HTTP 429 handling)

Slack rate limiting requirement
"""

import time
from unittest.mock import Mock, patch

import pytest

from src.models.rate_limit import RateLimitCounter
from src.repositories.rate_limit_repo import RateLimitCounterRepository
from src.services.slack_rate_limiter import SlackRateLimiter


class TestSlackRateLimiting:
    """Test Slack rate limiting workflow."""

    @pytest.fixture
    def rate_limit_repo(self):
        """Create rate limit repository."""
        return RateLimitCounterRepository()

    @pytest.fixture
    def mock_sqs_client(self):
        """Create mock SQS client."""
        mock_sqs = Mock()
        mock_sqs.send_message.return_value = {"MessageId": "test-msg-123"}
        return mock_sqs

    @pytest.fixture
    def rate_limiter(self, rate_limit_repo, mock_sqs_client):
        """Create rate limiter with mocked SQS."""
        limiter = SlackRateLimiter(
            rate_limit_repo=rate_limit_repo, sqs_client=mock_sqs_client, rate_limit_per_minute=20
        )
        limiter.sqs_queue_url = "https://sqs.us-east-1.amazonaws.com/123/test-queue"
        return limiter

    def test_proactive_rate_limit_under_threshold(self, rate_limiter, rate_limit_repo):
        """
        Test proactive rate limit check when under threshold.

        Scenario:
        1. Send 10 messages in current minute
        2. Check if 11th can be sent
        3. Verify check passes (remaining capacity = 10)
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Simulate 10 messages sent
        for _ in range(10):
            rate_limit_repo.increment_counter(workspace_id)

        # Check if we can send more
        can_send, remaining = rate_limiter.check_proactive_limit(workspace_id)

        assert can_send is True
        assert remaining == 10  # 20 limit - 10 sent = 10 remaining

    def test_proactive_rate_limit_at_threshold(self, rate_limiter, rate_limit_repo):
        """
        Test proactive rate limit check at threshold.

        Scenario:
        1. Send 20 messages in current minute
        2. Check if 21st can be sent
        3. Verify check fails (rate limited)
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Simulate 20 messages sent (at limit)
        for _ in range(20):
            rate_limit_repo.increment_counter(workspace_id)

        # Check if we can send more
        can_send, remaining = rate_limiter.check_proactive_limit(workspace_id)

        assert can_send is False
        assert remaining == 0

    @patch("src.services.slack_rate_limiter.metrics")
    def test_21_messages_in_1_minute_21st_queued(self, mock_metrics, rate_limiter, rate_limit_repo, mock_sqs_client):
        """
        Test sending 21 messages in 1 minute → 21st gets queued (T050o primary scenario).

        Scenario:
        1. Send 20 messages successfully (under limit)
        2. Try to send 21st message
        3. Verify 21st message is queued to SQS
        4. Verify CloudWatch metrics emitted
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Send 20 messages (should succeed)
        for i in range(20):
            can_send, remaining = rate_limiter.check_proactive_limit(workspace_id)
            assert can_send is True, f"Message {i + 1} should be allowed"

            # Acquire slot after "sending"
            rate_limiter.acquire_send_slot(workspace_id)

        # Try to send 21st message
        message_data = {"content": {"title": "Test notification", "request_id": "req-123"}, "target": "C12345678"}

        queued = rate_limiter.queue_if_rate_limited(workspace_id, message_data)

        # Verify 21st message was queued
        assert queued is True

        # Verify SQS send_message was called
        mock_sqs_client.send_message.assert_called_once()
        call_args = mock_sqs_client.send_message.call_args

        assert call_args.kwargs["QueueUrl"] == rate_limiter.sqs_queue_url
        assert call_args.kwargs["DelaySeconds"] == 60  # 1 minute delay

        # Verify message body contains workspace_id and data
        import json

        message_body = json.loads(call_args.kwargs["MessageBody"])
        assert message_body["workspace_id"] == workspace_id
        assert message_body["type"] == "slack_rate_limited"

        # Verify metric emitted
        mock_metrics.put_metric.assert_called()

    def test_counter_increments_correctly(self, rate_limit_repo):
        """
        Test message counter increments atomically.

        Scenario:
        1. Increment counter 5 times
        2. Verify count = 5
        3. Check counter attributes
        """
        workspace_id = "T_TEST_WORKSPACE"

        for i in range(5):
            counter = rate_limit_repo.increment_counter(workspace_id)
            assert counter.message_count == i + 1

        # Verify final count
        counter = rate_limit_repo.get_count(workspace_id)
        assert counter is not None
        assert counter.message_count == 5
        assert counter.workspace_id == workspace_id

    def test_counter_auto_expires_ttl(self, rate_limit_repo):
        """
        Test counter auto-expires after 1 minute (DynamoDB TTL).

        Note: This test verifies TTL is set correctly.
        Actual expiry is handled by DynamoDB asynchronously.

        Scenario:
        1. Create counter
        2. Verify TTL is set to ~2 minutes from now
        3. Check is_expired() logic
        """
        workspace_id = "T_TEST_WORKSPACE"

        counter = rate_limit_repo.increment_counter(workspace_id)

        # Verify TTL is set (should be ~2 minutes from now)
        current_time = int(time.time())
        assert counter.ttl is not None
        assert counter.ttl > current_time
        assert counter.ttl <= current_time + 130  # Within 2 minutes + buffer

        # Verify not expired
        assert counter.is_expired() is False

    def test_reactive_rate_limiting_short_retry(self, rate_limiter):
        """
        Test reactive rate limiting with short Retry-After (≤60s).

        Scenario:
        1. Slack returns HTTP 429 with Retry-After: 30s
        2. Verify handler returns should_retry=True, delay=30s
        3. Caller should wait and retry
        """
        workspace_id = "T_TEST_WORKSPACE"
        retry_after = 30  # 30 seconds
        message_data = {"content": "test"}

        should_retry, delay = rate_limiter.handle_rate_limit_response(
            workspace_id=workspace_id, retry_after=retry_after, message_data=message_data
        )

        assert should_retry is True
        assert delay == 30

    @patch("src.services.slack_rate_limiter.metrics")
    def test_reactive_rate_limiting_long_retry(self, mock_metrics, rate_limiter, mock_sqs_client):
        """
        Test reactive rate limiting with long Retry-After (>60s).

        Scenario:
        1. Slack returns HTTP 429 with Retry-After: 120s
        2. Verify handler queues to SQS (don't wait)
        3. Verify should_retry=False
        4. Verify CloudWatch metric emitted
        """
        workspace_id = "T_TEST_WORKSPACE"
        retry_after = 120  # 2 minutes
        message_data = {"content": "test", "target": "C123"}

        should_retry, delay = rate_limiter.handle_rate_limit_response(
            workspace_id=workspace_id, retry_after=retry_after, message_data=message_data
        )

        # Should queue to SQS, not retry immediately
        assert should_retry is False
        assert delay is None

        # Verify SQS called
        mock_sqs_client.send_message.assert_called_once()
        call_args = mock_sqs_client.send_message.call_args
        assert call_args.kwargs["DelaySeconds"] == 120

        # Verify metric emitted
        mock_metrics.put_metric.assert_any_call("slack.rate_limit.hit", 1)

    def test_get_rate_limit_status(self, rate_limiter, rate_limit_repo):
        """
        Test getting current rate limit status for workspace.

        Scenario:
        1. Send 15 messages
        2. Get rate limit status
        3. Verify status shows: count=15, remaining=5, not rate limited
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Send 15 messages
        for _ in range(15):
            rate_limit_repo.increment_counter(workspace_id)

        # Get status
        status = rate_limiter.get_rate_limit_status(workspace_id)

        assert status["workspace_id"] == workspace_id
        assert status["message_count"] == 15
        assert status["limit"] == 20
        assert status["remaining"] == 5
        assert status["is_rate_limited"] is False

    def test_rate_limit_status_when_limited(self, rate_limiter, rate_limit_repo):
        """
        Test rate limit status when at/over limit.

        Scenario:
        1. Send 20+ messages
        2. Get rate limit status
        3. Verify status shows: remaining=0, is_rate_limited=True
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Send 22 messages (over limit)
        for _ in range(22):
            rate_limit_repo.increment_counter(workspace_id)

        # Get status
        status = rate_limiter.get_rate_limit_status(workspace_id)

        assert status["message_count"] == 22
        assert status["remaining"] == 0
        assert status["is_rate_limited"] is True

    def test_multiple_workspaces_independent_limits(self, rate_limiter, rate_limit_repo):
        """
        Test that different workspaces have independent rate limits.

        Scenario:
        1. Send 20 messages to workspace A (at limit)
        2. Send 5 messages to workspace B
        3. Verify workspace A is rate limited
        4. Verify workspace B is NOT rate limited
        """
        workspace_a = "T_WORKSPACE_A"
        workspace_b = "T_WORKSPACE_B"

        # Fill workspace A to limit
        for _ in range(20):
            rate_limit_repo.increment_counter(workspace_a)

        # Send some to workspace B
        for _ in range(5):
            rate_limit_repo.increment_counter(workspace_b)

        # Check limits
        can_send_a, remaining_a = rate_limiter.check_proactive_limit(workspace_a)
        can_send_b, remaining_b = rate_limiter.check_proactive_limit(workspace_b)

        assert can_send_a is False  # Workspace A at limit
        assert remaining_a == 0

        assert can_send_b is True  # Workspace B has capacity
        assert remaining_b == 15

    def test_counter_resets_in_new_minute(self, rate_limiter, rate_limit_repo):
        """
        Test that counter resets in new minute.

        Scenario:
        1. Send 20 messages in minute 1
        2. Wait for minute boundary (or simulate)
        3. Send message in minute 2
        4. Verify new counter created, can send
        """
        workspace_id = "T_TEST_WORKSPACE"

        # Get current minute
        current_minute = RateLimitCounter.get_current_minute_timestamp()

        # Fill current minute to limit
        for _ in range(20):
            counter = rate_limit_repo.increment_counter(workspace_id)
            # Force same minute
            assert counter.minute_timestamp == current_minute

        # Verify at limit
        can_send, remaining = rate_limiter.check_proactive_limit(workspace_id)
        assert can_send is False

        # Simulate new minute by incrementing timestamp
        next_minute = current_minute + 60

        # Create counter for next minute
        with patch("src.models.rate_limit.time.time", return_value=next_minute):
            counter = rate_limit_repo.increment_counter(workspace_id)
            assert counter.minute_timestamp == next_minute
            assert counter.message_count == 1  # New counter

        # Verify can send in new minute
        # (Would need to mock time.time() in check as well for full test)

    def test_sqs_queue_message_format(self, rate_limiter, mock_sqs_client):
        """
        Test SQS message format for queued messages.

        Scenario:
        1. Queue a rate-limited message
        2. Verify SQS message has correct format
        3. Verify MessageAttributes set correctly
        """
        workspace_id = "T_TEST_WORKSPACE"
        message_data = {"content": {"title": "Test", "request_id": "req-123"}, "target": "C123456"}

        success = rate_limiter._queue_message_to_sqs(
            workspace_id=workspace_id, message_data=message_data, delay_seconds=60
        )

        assert success is True

        # Verify SQS call
        mock_sqs_client.send_message.assert_called_once()
        call_args = mock_sqs_client.send_message.call_args

        # Check message body
        import json

        body = json.loads(call_args.kwargs["MessageBody"])
        assert body["type"] == "slack_rate_limited"
        assert body["workspace_id"] == workspace_id
        assert body["message_data"] == message_data
        assert "queued_at" in body

        # Check message attributes
        attrs = call_args.kwargs["MessageAttributes"]
        assert attrs["workspace_id"]["StringValue"] == workspace_id
        assert attrs["message_type"]["StringValue"] == "slack_rate_limited"

    def test_rate_limiter_with_no_sqs_queue(self, rate_limit_repo):
        """
        Test rate limiter behavior when SQS queue not configured.

        Scenario:
        1. Create limiter without SQS queue URL
        2. Try to queue message
        3. Verify returns False (cannot queue)
        """
        limiter = SlackRateLimiter(rate_limit_repo=rate_limit_repo, rate_limit_per_minute=20)
        limiter.sqs_queue_url = None  # No queue configured

        success = limiter._queue_message_to_sqs(workspace_id="T_TEST", message_data={"test": "data"}, delay_seconds=60)

        assert success is False
