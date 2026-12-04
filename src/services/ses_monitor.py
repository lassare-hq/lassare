"""
SES Quota Monitor Service

Monitor AWS SES sending quota and rate limits.

Responsibilities:
- Poll SES GetSendQuota API to track quota utilization
- Detect SES sandbox mode (production blocker)
- Emit CloudWatch metrics for alerting
- Implement token bucket rate limiter to respect SES sending limits
"""

import logging
import os
import threading
import time
from datetime import datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class TokenBucketRateLimiter:
    """
    Token bucket rate limiter for SES email sending.

    Ensures email sends respect SES MaxSendRate limit.
    Default: 10 emails/second (configurable via SES_MAX_SEND_RATE env var)
    """

    def __init__(self, rate: float = 10.0, capacity: float | None = None):
        """
        Initialize token bucket rate limiter.

        Args:
            rate: Tokens per second (emails per second)
            capacity: Max bucket capacity (defaults to rate * 2)
        """
        self.rate = rate
        self.capacity = capacity or (rate * 2)
        self.tokens = self.capacity
        self.last_update = time.time()
        self.lock = threading.Lock()

        logger.info("Initialized TokenBucketRateLimiter", extra={"rate": self.rate, "capacity": self.capacity})

    def acquire(self, tokens: int = 1) -> bool:
        """
        Acquire tokens from bucket (non-blocking).

        Args:
            tokens: Number of tokens to acquire

        Returns:
            True if tokens acquired, False if insufficient tokens
        """
        with self.lock:
            now = time.time()
            elapsed = now - self.last_update

            # Add tokens based on elapsed time
            self.tokens = min(self.capacity, self.tokens + (elapsed * self.rate))
            self.last_update = now

            # Check if enough tokens available
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            else:
                return False

    def wait_for_token(self, tokens: int = 1, timeout: float = 10.0) -> bool:
        """
        Wait for tokens to become available (blocking with timeout).

        Args:
            tokens: Number of tokens to acquire
            timeout: Maximum wait time in seconds

        Returns:
            True if tokens acquired, False if timeout
        """
        start_time = time.time()

        while time.time() - start_time < timeout:
            if self.acquire(tokens):
                return True

            # Calculate wait time until next token
            with self.lock:
                tokens_needed = tokens - self.tokens
                wait_time = min(tokens_needed / self.rate, timeout - (time.time() - start_time))

            if wait_time > 0:
                time.sleep(wait_time)

        return False


class SESQuotaMonitor:
    """
    Monitor AWS SES sending quota and sandbox mode.

    Features:
    - Polls GetSendQuota API every 5 minutes
    - Emits CloudWatch metrics for quota utilization and sandbox status
    - Provides rate limiting to respect SES MaxSendRate
    """

    def __init__(
        self,
        ses_client: Any | None = None,
        poll_interval: int = 300,  # 5 minutes
        max_send_rate: float | None = None,
    ):
        """
        Initialize SES quota monitor.

        Args:
            ses_client: AWS SES client (defaults to boto3.client('ses'))
            poll_interval: Seconds between quota polls (default: 300)
            max_send_rate: Max emails/second (defaults to env var or 10)
        """
        # Use SES_REGION (us-east-1 where SES is configured)
        ses_region = os.getenv("SES_REGION", "us-east-1")
        self.ses_client = ses_client or boto3.client("ses", region_name=ses_region)
        self.poll_interval = poll_interval

        # Get max send rate from env var or default to 10 emails/second
        if max_send_rate is None:
            max_send_rate = float(os.getenv("SES_MAX_SEND_RATE", "10.0"))

        self.rate_limiter = TokenBucketRateLimiter(rate=max_send_rate)

        # Quota tracking
        self.quota_data: dict[str, Any] | None = None
        self.last_poll_time: datetime | None = None
        self.is_sandbox: bool | None = None

        logger.info(
            "Initialized SESQuotaMonitor", extra={"poll_interval": self.poll_interval, "max_send_rate": max_send_rate}
        )

    def poll_quota(self) -> dict[str, Any]:
        """
        Poll SES GetSendQuota API and emit metrics.

        Returns:
            Dict with quota data:
            - Max24HourSend: Max emails in 24 hours
            - MaxSendRate: Max emails per second
            - SentLast24Hours: Emails sent in last 24 hours
        """
        try:
            response = self.ses_client.get_send_quota()

            self.quota_data = {
                "max_24h": response["Max24HourSend"],
                "max_rate": response["MaxSendRate"],
                "sent_24h": response["SentLast24Hours"],
            }
            self.last_poll_time = datetime.utcnow()

            # Calculate utilization percentage
            if self.quota_data["max_24h"] > 0:
                utilization = (self.quota_data["sent_24h"] / self.quota_data["max_24h"]) * 100
            else:
                utilization = 0.0

            # Emit CloudWatch metrics
            metrics.put_metric("ses.quota.utilization", utilization)
            metrics.put_metric("ses.quota.sent_24h", self.quota_data["sent_24h"])
            metrics.put_metric("ses.quota.max_24h", self.quota_data["max_24h"])
            metrics.put_metric("ses.quota.max_rate", self.quota_data["max_rate"])

            logger.info(
                "Polled SES quota",
                extra={
                    "utilization": f"{utilization:.2f}%",
                    "sent_24h": self.quota_data["sent_24h"],
                    "max_24h": self.quota_data["max_24h"],
                    "max_rate": self.quota_data["max_rate"],
                },
            )

            return self.quota_data

        except ClientError as e:
            logger.error(
                f"Failed to poll SES quota: {e}", extra={"error_code": e.response["Error"]["Code"]}, exc_info=True
            )
            raise

    def check_sandbox_mode(self) -> bool:
        """
        Check if SES is in sandbox mode.

        Sandbox mode restricts sending to verified addresses only,
        which blocks production email delivery.

        Returns:
            True if in sandbox mode, False if production mode
        """
        try:
            # Check account sending enabled status
            response = self.ses_client.get_account_sending_enabled()
            sending_enabled = response.get("Enabled", False)

            # In sandbox mode, sending is typically enabled but restricted
            # We detect sandbox by checking if quota is suspiciously low
            # (sandbox default is 200 emails/24h, production starts at 50,000+)

            if self.quota_data:
                is_sandbox = self.quota_data["max_24h"] < 1000
            else:
                # If quota not polled yet, poll now
                self.poll_quota()
                is_sandbox = self.quota_data["max_24h"] < 1000

            self.is_sandbox = is_sandbox

            # Emit CloudWatch metric
            metrics.put_metric("ses.sandbox.mode", 1 if is_sandbox else 0)

            if is_sandbox:
                logger.warning(
                    "SES is in SANDBOX mode - production email blocked!",
                    extra={"max_24h": self.quota_data["max_24h"], "sending_enabled": sending_enabled},
                )
            else:
                logger.info(
                    "SES is in PRODUCTION mode",
                    extra={"max_24h": self.quota_data["max_24h"], "sending_enabled": sending_enabled},
                )

            return is_sandbox

        except ClientError as e:
            logger.error(
                f"Failed to check SES sandbox mode: {e}",
                extra={"error_code": e.response["Error"]["Code"]},
                exc_info=True,
            )
            return True  # Assume sandbox if check fails (safer)

    def should_poll(self) -> bool:
        """
        Check if quota should be polled based on poll_interval.

        Returns:
            True if poll_interval has elapsed since last poll
        """
        if self.last_poll_time is None:
            return True

        elapsed = (datetime.utcnow() - self.last_poll_time).total_seconds()
        return elapsed >= self.poll_interval

    def acquire_send_token(self, timeout: float = 10.0) -> bool:
        """
        Acquire token to send email (respects rate limit).

        Args:
            timeout: Max wait time in seconds

        Returns:
            True if token acquired, False if timeout
        """
        # Poll quota if needed
        if self.should_poll():
            try:
                self.poll_quota()
                self.check_sandbox_mode()
            except Exception as e:
                logger.warning(f"Quota poll failed during send: {e}")

        # Acquire rate limit token
        acquired = self.rate_limiter.wait_for_token(tokens=1, timeout=timeout)

        if not acquired:
            logger.warning("Rate limit token acquisition timeout", extra={"timeout": timeout})
            metrics.put_metric("ses.rate_limit.timeout", 1)

        return acquired

    def get_quota_summary(self) -> dict[str, Any]:
        """
        Get current quota summary.

        Returns:
            Dict with quota summary or None if not polled yet
        """
        if self.quota_data is None:
            return {"status": "not_polled", "message": "Quota not yet polled"}

        utilization = 0.0
        if self.quota_data["max_24h"] > 0:
            utilization = (self.quota_data["sent_24h"] / self.quota_data["max_24h"]) * 100

        return {
            "status": "active",
            "utilization_percent": round(utilization, 2),
            "sent_last_24h": self.quota_data["sent_24h"],
            "max_24h": self.quota_data["max_24h"],
            "max_rate": self.quota_data["max_rate"],
            "is_sandbox": self.is_sandbox,
            "last_poll": self.last_poll_time.isoformat() if self.last_poll_time else None,
        }


# Global instance (lazy initialization)
_quota_monitor: SESQuotaMonitor | None = None


def get_ses_quota_monitor(ses_client: Any | None = None, max_send_rate: float | None = None) -> SESQuotaMonitor:
    """
    Get global SESQuotaMonitor instance (singleton).

    Args:
        ses_client: AWS SES client (only used on first call)
        max_send_rate: Max emails/second (only used on first call)

    Returns:
        SESQuotaMonitor instance
    """
    global _quota_monitor

    if _quota_monitor is None:
        _quota_monitor = SESQuotaMonitor(ses_client=ses_client, max_send_rate=max_send_rate)

    return _quota_monitor
