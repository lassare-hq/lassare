"""
Caching Utilities

Caching layer for frequently accessed data.

Provides:
- In-memory LRU cache with TTL
- Redis-compatible interface (easy migration)
- Cache warming for hot keys
- Metrics tracking (hit/miss rates)
- Thread-safe operations

Performance Optimization
"""

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from functools import wraps
from typing import Any

from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class LRUCache:
    """
    Thread-safe LRU cache with TTL support.

    Features:
    - Least Recently Used eviction
    - Time-to-Live (TTL) expiration
    - Maximum size limit
    - Thread-safe operations
    - Cache statistics (hits, misses, evictions)
    """

    def __init__(self, max_size: int = 1000, default_ttl_seconds: int = 300):
        """
        Initialize LRU cache.

        Args:
            max_size: Maximum number of items in cache
            default_ttl_seconds: Default TTL in seconds (5 minutes)
        """
        self.max_size = max_size
        self.default_ttl = default_ttl_seconds
        self._cache: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self._lock = threading.RLock()

        # Statistics
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: str) -> Any | None:
        """
        Get value from cache.

        Args:
            key: Cache key

        Returns:
            Cached value or None if not found/expired
        """
        with self._lock:
            if key not in self._cache:
                self._misses += 1
                metrics.put_metric("cache.miss", 1)
                logger.debug(f"Cache MISS: {key}")
                return None

            value, expires_at = self._cache[key]

            # Check if expired
            if time.time() > expires_at:
                # Expired - remove
                del self._cache[key]
                self._misses += 1
                metrics.put_metric("cache.miss", 1)
                logger.debug(f"Cache MISS (expired): {key}")
                return None

            # Hit - move to end (mark as recently used)
            self._cache.move_to_end(key)
            self._hits += 1
            metrics.put_metric("cache.hit", 1)
            logger.debug(f"Cache HIT: {key}")

            return value

    def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        """
        Set value in cache.

        Args:
            key: Cache key
            value: Value to cache
            ttl_seconds: TTL in seconds (defaults to default_ttl)
        """
        with self._lock:
            ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
            expires_at = time.time() + ttl

            # Add to cache
            self._cache[key] = (value, expires_at)
            self._cache.move_to_end(key)

            # Evict oldest if over capacity
            if len(self._cache) > self.max_size:
                evicted_key = next(iter(self._cache))
                del self._cache[evicted_key]
                self._evictions += 1
                metrics.put_metric("cache.eviction", 1)
                logger.debug(f"Cache EVICTION (LRU): {evicted_key}")

            logger.debug(f"Cache SET: {key} (TTL: {ttl}s)")

    def delete(self, key: str) -> bool:
        """
        Delete key from cache.

        Args:
            key: Cache key

        Returns:
            True if key existed, False otherwise
        """
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                logger.debug(f"Cache DELETE: {key}")
                return True
            return False

    def clear(self) -> None:
        """Clear entire cache."""
        with self._lock:
            self._cache.clear()
            logger.info("Cache CLEARED")

    def invalidate_pattern(self, pattern: str) -> int:
        """
        Invalidate all keys matching pattern.

        Args:
            pattern: Key pattern (e.g., "company:*")

        Returns:
            Number of keys invalidated
        """
        with self._lock:
            # Simple prefix matching
            keys_to_delete = [key for key in self._cache.keys() if key.startswith(pattern.rstrip("*"))]

            for key in keys_to_delete:
                del self._cache[key]

            logger.info(f"Cache INVALIDATE: {pattern} ({len(keys_to_delete)} keys)")
            return len(keys_to_delete)

    def get_stats(self) -> dict[str, Any]:
        """
        Get cache statistics.

        Returns:
            Dict with hits, misses, evictions, size, hit_rate
        """
        with self._lock:
            total_requests = self._hits + self._misses
            hit_rate = self._hits / total_requests if total_requests > 0 else 0.0

            return {
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "size": len(self._cache),
                "max_size": self.max_size,
                "hit_rate": hit_rate,
            }


class CacheManager:
    """
    Application-wide cache manager.

    Manages multiple cache namespaces with different TTLs.
    """

    def __init__(self):
        """Initialize cache manager with default caches."""
        # Settings cache (5-minute TTL, high priority)
        self.settings_cache = LRUCache(max_size=1000, default_ttl_seconds=300)

        # User/auth cache (1-minute TTL)
        self.auth_cache = LRUCache(max_size=5000, default_ttl_seconds=60)

        # General purpose cache (10-minute TTL)
        self.general_cache = LRUCache(max_size=500, default_ttl_seconds=600)

    def get_cache(self, namespace: str) -> LRUCache:
        """
        Get cache by namespace.

        Args:
            namespace: Cache namespace ("settings", "auth", "general")

        Returns:
            LRUCache instance
        """
        if namespace == "settings":
            return self.settings_cache
        elif namespace == "auth":
            return self.auth_cache
        else:
            return self.general_cache

    def get_all_stats(self) -> dict[str, dict[str, Any]]:
        """Get statistics for all caches."""
        return {
            "settings": self.settings_cache.get_stats(),
            "auth": self.auth_cache.get_stats(),
            "general": self.general_cache.get_stats(),
        }

    def warm_settings_cache(self, company_settings_loader: Callable[[str], Any], company_ids: list[str]) -> None:
        """
        Warm settings cache with frequently accessed companies.

        Args:
            company_settings_loader: Function to load company settings
            company_ids: List of company IDs to pre-load
        """
        logger.info(f"Warming settings cache for {len(company_ids)} companies")

        for company_id in company_ids:
            try:
                settings = company_settings_loader(company_id)
                cache_key = f"company:{company_id}"
                self.settings_cache.set(cache_key, settings)
            except Exception as e:
                logger.error(f"Failed to warm cache for company {company_id}: {e}")

        logger.info("Cache warming complete")


# ========================================================================
# Decorators
# ========================================================================


def cached(cache_key_fn: Callable[..., str], ttl_seconds: int = 300, namespace: str = "general"):
    """
    Decorator for caching function results.

    Args:
        cache_key_fn: Function to generate cache key from args
        ttl_seconds: Cache TTL in seconds
        namespace: Cache namespace

    Usage:
        @cached(
            cache_key_fn=lambda company_id: f"company:{company_id}",
            ttl_seconds=300,
            namespace="settings"
        )
        def get_company_settings(company_id: str):
            return fetch_from_db(company_id)
    """

    def decorator(func: Callable):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Generate cache key
            cache_key = cache_key_fn(*args, **kwargs)

            # Get cache
            cache = cache_manager.get_cache(namespace)

            # Check cache
            cached_value = cache.get(cache_key)
            if cached_value is not None:
                return cached_value

            # Cache miss - call function
            result = func(*args, **kwargs)

            # Store in cache
            if result is not None:
                cache.set(cache_key, result, ttl_seconds)

            return result

        return wrapper

    return decorator


def cache_invalidate(cache_key_fn: Callable[..., str], namespace: str = "general"):
    """
    Decorator to invalidate cache after function execution.

    Useful for update/delete operations.

    Args:
        cache_key_fn: Function to generate cache key from args
        namespace: Cache namespace

    Usage:
        @cache_invalidate(
            cache_key_fn=lambda company_id: f"company:{company_id}",
            namespace="settings"
        )
        def update_company_settings(company_id: str, updates: dict):
            ...
    """

    def decorator(func: Callable):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Call function
            result = func(*args, **kwargs)

            # Invalidate cache
            cache_key = cache_key_fn(*args, **kwargs)
            cache = cache_manager.get_cache(namespace)
            cache.delete(cache_key)

            logger.info(f"Invalidated cache: {cache_key}")

            return result

        return wrapper

    return decorator


# ========================================================================
# Global cache manager
# ========================================================================

cache_manager = CacheManager()


# ========================================================================
# Cache warming on startup
# ========================================================================


def warm_cache_on_startup():
    """
    Warm cache with frequently accessed data on Lambda cold start.

    Should be called in Lambda initialization phase (outside handler).
    """
    # TODO: Load most active company IDs from CloudWatch metrics or config
    # For now, this is a placeholder
    logger.info("Cache warming not implemented - will warm on first access")


# Example usage for ConfigService
def cache_company_settings(company_id: str) -> str:
    """Generate cache key for company settings."""
    return f"company:{company_id}"


def cache_project_settings(project_id: str, company_id: str) -> str:
    """Generate cache key for project settings."""
    return f"project:{project_id}"
