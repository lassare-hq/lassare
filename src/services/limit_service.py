"""
Per-company request rate limiting for WebSocket handlers.

A DynamoDB-backed token bucket shared across Lambda instances. The limit
is set with the RATE_LIMIT_PER_MINUTE setting.
"""

import logging
import math
import time
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class LimitCheckResult:
    """Result of a limit check."""

    allowed: bool
    reason: str | None = None
    error_code: str | None = None
    usage: dict[str, Any] | None = None
    retry_after: int | None = None  # Seconds to wait before retry


class RateLimitBucket:
    """
    DynamoDB-backed rate limiter using token bucket algorithm.

    Features:
    - Distributed rate limiting across Lambda instances
    - Token bucket refill based on elapsed time
    - TTL-based cleanup (buckets expire after 2 hours)
    """

    def __init__(self, table=None):
        """Initialize rate limiter with DynamoDB table."""
        if table is None:
            settings = get_settings()
            dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
            self._table = dynamodb.Table(settings.dynamodb_table_name)
        else:
            self._table = table

    def check_rate_limit(
        self,
        company_id: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> tuple[bool, int | None]:
        """
        Check if request is within rate limit using token bucket algorithm.

        Args:
            company_id: Company ID for rate limiting
            max_requests: Maximum requests per window
            window_seconds: Time window in seconds (default: 60)

        Returns:
            Tuple of (allowed: bool, retry_after_seconds: Optional[int])
            - allowed: True if request allowed, False if rate limited
            - retry_after_seconds: Seconds to wait before retry (only if rate limited)
        """
        try:
            current_time = time.time()
            key = f"company:{company_id}"

            # Get existing bucket or create new
            bucket = self._get_or_create_bucket(key, max_requests, current_time)

            # Calculate tokens to add based on elapsed time
            elapsed = current_time - bucket["last_refill"]
            refill_rate = max_requests / window_seconds  # tokens per second
            tokens_to_add = elapsed * refill_rate

            # Update token count (cap at max_requests)
            new_tokens = min(bucket["tokens"] + tokens_to_add, max_requests)

            # Check if request can be served
            if new_tokens >= 1.0:
                # Allow request, consume 1 token
                updated_tokens = new_tokens - 1.0
                self._update_bucket(key, updated_tokens, current_time)

                logger.debug(
                    f"Rate limit OK for {company_id}: {updated_tokens:.2f} tokens remaining",
                    extra={"company_id": company_id, "tokens": updated_tokens},
                )

                return True, None
            else:
                # Rate limited - calculate retry_after
                tokens_needed = 1.0 - new_tokens
                retry_after = math.ceil(tokens_needed / refill_rate)

                logger.warning(
                    f"Rate limit exceeded for {company_id}: {new_tokens:.2f} tokens, retry after {retry_after}s",
                    extra={"company_id": company_id, "tokens": new_tokens, "retry_after": retry_after},
                )

                return False, retry_after

        except Exception as e:
            logger.error(f"Rate limit check failed for {company_id}: {e}", exc_info=True)
            # Fail open: allow request on error (better than blocking all traffic)
            return True, None

    def _get_or_create_bucket(
        self,
        key: str,
        max_requests: int,
        current_time: float,
    ) -> dict[str, Any]:
        """Get existing rate limit bucket or create new."""
        try:
            response = self._table.get_item(
                Key={"PK": f"RATELIMIT#{key}", "SK": "BUCKET"}
            )

            if "Item" in response:
                item = response["Item"]
                return {
                    "tokens": float(item.get("tokens", max_requests)),
                    "last_refill": float(item.get("last_refill", current_time)),
                }

        except ClientError as e:
            logger.error(f"Failed to get rate limit bucket: {e}", exc_info=True)

        # Create new bucket (full tokens)
        return {"tokens": float(max_requests), "last_refill": current_time}

    def _update_bucket(self, key: str, tokens: float, current_time: float) -> None:
        """Update rate limit bucket in DynamoDB."""
        try:
            # TTL: Expire bucket after 2 hours (auto-cleanup)
            ttl = int(current_time + 7200)

            self._table.put_item(
                Item={
                    "PK": f"RATELIMIT#{key}",
                    "SK": "BUCKET",
                    "EntityType": "RATE_LIMIT_BUCKET",
                    "tokens": str(tokens),  # Store as string for precision
                    "last_refill": str(current_time),
                    "ttl": ttl,
                }
            )

        except ClientError as e:
            logger.error(f"Failed to update rate limit bucket: {e}", exc_info=True)


class LimitService:
    """Checks the per-minute request rate limit for a company."""

    def __init__(
        self,
        rate_limit_bucket: RateLimitBucket | None = None,
        rate_limit_per_minute: int | None = None,
    ):
        self._rate_limit_bucket = rate_limit_bucket
        self._rate_limit_per_minute = rate_limit_per_minute

    @property
    def rate_limit_bucket(self) -> RateLimitBucket:
        """Lazy-load rate limit bucket."""
        if self._rate_limit_bucket is None:
            self._rate_limit_bucket = RateLimitBucket()
        return self._rate_limit_bucket

    @property
    def rate_limit_per_minute(self) -> int:
        if self._rate_limit_per_minute is None:
            self._rate_limit_per_minute = get_settings().rate_limit_per_minute
        return self._rate_limit_per_minute

    def check_limits(self, company_id: str) -> LimitCheckResult:
        """
        Check if a company can make a request.

        Args:
            company_id: Company ID

        Returns:
            LimitCheckResult with allowed status and retry_after if rate limited
        """
        try:
            rate_limit = self.rate_limit_per_minute
            allowed, retry_after = self.rate_limit_bucket.check_rate_limit(
                company_id=company_id,
                max_requests=rate_limit,
                window_seconds=60,
            )

            if not allowed:
                return LimitCheckResult(
                    allowed=False,
                    reason=f"Rate limit exceeded ({rate_limit}/min). Retry after {retry_after} seconds.",
                    error_code="RATE_LIMIT_EXCEEDED",
                    usage={"rate_limit": rate_limit, "window_seconds": 60},
                    retry_after=retry_after,
                )

            return LimitCheckResult(
                allowed=True,
                usage={"rate_limit": rate_limit, "window_seconds": 60},
            )

        except Exception as e:
            logger.error(f"Failed to check rate limit for {company_id}: {e}", exc_info=True)
            # Fail open - allow request on error
            return LimitCheckResult(allowed=True)


_limit_service: LimitService | None = None


def get_limit_service() -> LimitService:
    """Get singleton LimitService instance."""
    global _limit_service
    if _limit_service is None:
        _limit_service = LimitService()
    return _limit_service
