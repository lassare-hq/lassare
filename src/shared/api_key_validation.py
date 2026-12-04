"""
Shared API Key Validation

Used by BOTH:
- Gateway (Feature 001): Validates API keys for /v1/pause, /v1/decision, /v1/requests
- Portal (Feature 002): Validates API keys for management endpoints

Integration:
- Gateway queries Portal's DynamoDB table (lassare-portal-{env})
- Extracts company_id, environment_access for rate limiting
- Uses bcrypt for constant-time key comparison

Performance Optimization:
- In-memory LRU cache with 5-minute TTL for validated keys
- First request: ~100-150ms (DynamoDB + bcrypt verification)
- Cached requests: ~1-5ms (memory lookup)
- Lambda warm containers retain cache across invocations

IAM Requirements:
- Gateway Lambda needs read access to lassare-portal-{env} table
- Portal Lambda needs full access to lassare-portal-{env} table
"""

import logging
import os
import threading
from collections import OrderedDict
from datetime import UTC, datetime
from typing import NamedTuple

import bcrypt
import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Cache configuration
CACHE_TTL_SECONDS = 300  # 5 minutes - balance between security (revoked keys) and performance
CACHE_MAX_SIZE = 1000  # Maximum number of cached keys


class CacheEntry(NamedTuple):
    """Cache entry with validated key and expiration time."""
    validated_key: "ValidatedAPIKey"
    expires_at: datetime


class APIKeyCache:
    """
    Thread-safe LRU cache for validated API keys.

    Performance optimization to avoid bcrypt verification on every request.
    Keys are cached after successful validation with a 5-minute TTL.

    Security considerations:
    - Revoked keys will continue to work for up to 5 minutes (cache TTL)
    - This is acceptable for most use cases; critical systems can disable caching
    - Cache is cleared when Lambda container is recycled
    """

    def __init__(self, max_size: int = CACHE_MAX_SIZE, ttl_seconds: int = CACHE_TTL_SECONDS):
        self._cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self._lock = threading.Lock()
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds

    def get(self, key_prefix: str) -> "ValidatedAPIKey | None":
        """
        Get validated key from cache if not expired.

        Args:
            key_prefix: First 8 chars of API key (cache key)

        Returns:
            ValidatedAPIKey if cached and not expired, None otherwise
        """
        with self._lock:
            entry = self._cache.get(key_prefix)
            if entry is None:
                return None

            # Check if expired
            if datetime.now(UTC) > entry.expires_at:
                del self._cache[key_prefix]
                logger.debug(f"Cache entry expired for prefix: {key_prefix}")
                return None

            # Move to end (most recently used)
            self._cache.move_to_end(key_prefix)
            logger.debug(f"Cache hit for prefix: {key_prefix}")
            return entry.validated_key

    def set(self, key_prefix: str, validated_key: "ValidatedAPIKey") -> None:
        """
        Cache a validated key with TTL.

        Args:
            key_prefix: First 8 chars of API key (cache key)
            validated_key: Validated API key to cache
        """
        with self._lock:
            # Remove oldest entries if at capacity
            while len(self._cache) >= self._max_size:
                oldest_key = next(iter(self._cache))
                del self._cache[oldest_key]
                logger.debug(f"Evicted oldest cache entry: {oldest_key}")

            # Add new entry with TTL
            from datetime import timedelta
            expires_at = datetime.now(UTC) + timedelta(seconds=self._ttl_seconds)
            self._cache[key_prefix] = CacheEntry(validated_key, expires_at)
            logger.debug(f"Cached key for prefix: {key_prefix}, expires: {expires_at}")

    def invalidate(self, key_prefix: str) -> None:
        """Remove a key from cache (e.g., after revocation)."""
        with self._lock:
            if key_prefix in self._cache:
                del self._cache[key_prefix]
                logger.debug(f"Invalidated cache entry: {key_prefix}")

    def clear(self) -> None:
        """Clear all cached entries."""
        with self._lock:
            self._cache.clear()
            logger.info("API key cache cleared")

    @property
    def size(self) -> int:
        """Current number of cached entries."""
        return len(self._cache)


# Global cache instance (persists across Lambda invocations in warm containers)
_api_key_cache = APIKeyCache()

# Lazy-load DynamoDB resource to avoid AWS region errors during test imports
dynamodb = None


def _get_dynamodb_resource():
    """Lazy-load DynamoDB resource."""
    global dynamodb
    if dynamodb is None:
        dynamodb = boto3.resource("dynamodb")
    return dynamodb


# Lazy-load portal table
_portal_table = None


def _get_portal_table():
    """Lazy-load portal DynamoDB table."""
    global _portal_table
    if _portal_table is None:
        env = os.getenv("ENVIRONMENT", "dev")
        portal_table_name = os.getenv("PORTAL_TABLE_NAME", f"lassare-portal-{env}")
        _portal_table = _get_dynamodb_resource().Table(portal_table_name)
    return _portal_table


class ValidatedAPIKey:
    """Validated API key with metadata for rate limiting and access control"""

    def __init__(
        self,
        key_id: str,
        company_id: str,
        environment: str,
        created_at: datetime,
        expires_at: datetime | None = None,
    ):
        self.key_id = key_id
        self.company_id = company_id
        self.environment = environment
        self.created_at = created_at
        self.expires_at = expires_at

    @property
    def is_expired(self) -> bool:
        """Check if key has expired"""
        if not self.expires_at:
            return False
        return datetime.now(UTC) > self.expires_at


def validate_api_key(api_key: str, request_environment: str | None = None, use_cache: bool = True) -> ValidatedAPIKey | None:
    """
    Validate API key and check environment access.

    Used by Gateway to authenticate incoming requests.

    Performance:
    - First request: ~100-150ms (DynamoDB query + bcrypt verification)
    - Cached requests: ~1-5ms (in-memory lookup)
    - Cache TTL: 5 minutes (revoked keys may work for up to 5 min)

    Workflow:
    1. Check in-memory cache for validated key
    2. If cache miss: Query Portal's DynamoDB by prefix (GSI1)
    3. Verify full key with bcrypt (constant-time comparison)
    4. Check expiry, active status, environment access
    5. Cache validated key for 5 minutes
    6. Update last_used_at timestamp (async, non-blocking)
    7. Return ValidatedAPIKey with company_id for rate limiting

    Args:
        api_key: Full API key from Authorization header (e.g., "lsk_abc1...")
        request_environment: Environment being accessed (dev/staging/production)
        use_cache: Whether to use in-memory cache (default: True)

    Returns:
        ValidatedAPIKey if valid, None if invalid/expired/wrong environment

    Raises:
        None - returns None on any validation failure (fail closed)
    """
    try:
        # Extract prefix (first 8 chars, e.g., "lsk_abc1")
        if len(api_key) < 8:
            logger.warning("Invalid API key format: too short")
            return None

        key_prefix = api_key[:8]

        # Check cache first (if enabled)
        if use_cache:
            cached = _api_key_cache.get(key_prefix)
            if cached is not None:
                # Verify environment access (cache doesn't store this check)
                if request_environment is not None and cached.environment != "all" and cached.environment != request_environment:
                    logger.warning(
                        f"Cached key environment mismatch: {cached.environment} != {request_environment}",
                        extra={"key_id": cached.key_id},
                    )
                    return None

                # Check expiry (in case it expired since caching)
                if cached.is_expired:
                    logger.warning(f"Cached API key expired: {cached.key_id}")
                    _api_key_cache.invalidate(key_prefix)
                    return None

                logger.debug(
                    "API key validated from cache",
                    extra={"key_id": cached.key_id, "company_id": cached.company_id},
                )
                return cached

        # Cache miss - query DynamoDB
        response = _get_portal_table().query(
            IndexName="GSI1",
            KeyConditionExpression="GSI1PK = :prefix",
            FilterExpression="active = :active",
            ExpressionAttributeValues={":prefix": f"apikey#{key_prefix}", ":active": True},
            Limit=1,  # Should only be one active key with this prefix
        )

        items = response.get("Items", [])
        if not items:
            logger.warning(f"API key not found for prefix: {key_prefix}")
            return None

        key_item = items[0]

        # Verify full key with bcrypt (constant-time comparison, ~100ms)
        stored_hash = key_item["hashed_key"]
        if not bcrypt.checkpw(api_key.encode("utf-8"), stored_hash.encode("utf-8")):
            logger.warning(f"API key hash mismatch for key_id: {key_item['key_id']}")
            return None

        # Check if active (redundant with filter, but defensive)
        if not key_item.get("active", False):
            logger.warning(f"API key inactive: {key_item['key_id']}")
            return None

        # Parse timestamps
        created_at = datetime.fromisoformat(key_item["created_at"])
        expires_at = datetime.fromisoformat(key_item["expires_at"]) if key_item.get("expires_at") else None

        # Check expiry
        if expires_at and datetime.now(UTC) > expires_at:
            logger.warning(f"API key expired: {key_item['key_id']}")
            return None

        # Check environment access (skip if request_environment not provided)
        key_environment = key_item["environment"]
        if request_environment is not None and key_environment != "all" and key_environment != request_environment:
            logger.warning(
                f"API key environment mismatch: {key_environment} != {request_environment}",
                extra={"key_id": key_item["key_id"]},
            )
            return None

        # Check company status - block deleted companies
        company_id = key_item["company_id"]
        company_response = _get_portal_table().get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            ProjectionExpression="#s",
            ExpressionAttributeNames={"#s": "status"},
        )
        company_item = company_response.get("Item")
        if company_item and company_item.get("status") == "deleted":
            logger.warning(f"API key rejected - company deleted: {company_id}")
            return None

        # Build validated key
        validated = ValidatedAPIKey(
            key_id=key_item["key_id"],
            company_id=company_id,
            environment=key_environment,
            created_at=created_at,
            expires_at=expires_at,
        )

        # Cache the validated key (if caching enabled)
        if use_cache:
            _api_key_cache.set(key_prefix, validated)

        # Update last_used_at timestamp (async, best-effort)
        _update_last_used(key_item["company_id"], key_item["key_id"])

        logger.info(
            "API key validated successfully",
            extra={"key_id": validated.key_id, "company_id": validated.company_id, "environment": request_environment},
        )

        return validated

    except Exception as e:
        # Fail closed - any exception means invalid key
        logger.error(f"API key validation error: {e}", exc_info=True)
        return None


def _update_last_used(company_id: str, key_id: str) -> None:
    """
    Update last_used_at timestamp for an API key.

    Best-effort, non-blocking update. Failures are logged but not raised.

    Args:
        company_id: Company ID
        key_id: API key ID
    """
    try:
        _get_portal_table().update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"APIKEY#{key_id}"},
            UpdateExpression="SET last_used_at = :timestamp",
            ExpressionAttributeValues={":timestamp": datetime.now(UTC).isoformat()},
        )

        logger.debug(f"Updated last_used_at for API key {key_id}")

    except ClientError as e:
        # Non-critical update - log warning but don't raise
        logger.warning(f"Failed to update last_used_at for key {key_id}: {e}")


# Convenience function for Gateway middleware
def extract_and_validate_api_key(authorization_header: str | None, environment: str | None = None) -> ValidatedAPIKey | None:
    """
    Extract API key from Authorization header and validate.

    Args:
        authorization_header: Authorization header value (e.g., "Bearer lsk_dev_...")
        environment: Current environment (dev/staging/production)

    Returns:
        ValidatedAPIKey if valid, None otherwise
    """
    if not authorization_header:
        logger.warning("Missing Authorization header")
        return None

    # Extract key from "Bearer {key}" format
    parts = authorization_header.split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer":
        logger.warning(f"Invalid Authorization header format: {authorization_header}")
        return None

    api_key = parts[1]

    # Validate key
    return validate_api_key(api_key, environment)


# Cache management functions for monitoring and testing
def get_cache_stats() -> dict:
    """Get cache statistics for monitoring."""
    return {
        "size": _api_key_cache.size,
        "max_size": CACHE_MAX_SIZE,
        "ttl_seconds": CACHE_TTL_SECONDS,
    }


def invalidate_cache_entry(key_prefix: str) -> None:
    """
    Invalidate a cached API key entry.

    Can be called when a key is revoked to force immediate re-validation.

    Args:
        key_prefix: First 8 chars of API key to invalidate
    """
    _api_key_cache.invalidate(key_prefix)


def clear_cache() -> None:
    """Clear the entire API key cache. Use with caution in production."""
    _api_key_cache.clear()
