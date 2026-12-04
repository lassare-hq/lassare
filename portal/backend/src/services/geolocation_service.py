"""
IP Geolocation Service

Provides IP-to-location lookup for session tracking.

Uses ip-api.com (free, no API key required for non-commercial use).
Includes caching to minimize API calls and handle rate limits.
"""

import logging
from dataclasses import dataclass
from functools import lru_cache

import httpx

logger = logging.getLogger(__name__)

# ip-api.com free tier: 45 requests/minute, no API key needed
IP_API_URL = "http://ip-api.com/json/{ip}?fields=status,message,country,city"
IP_API_TIMEOUT = 2.0  # seconds - don't slow down login if API is slow


@dataclass
class GeoLocation:
    """Geolocation data from IP lookup."""

    country: str | None
    city: str | None

    @property
    def display_location(self) -> str | None:
        """Format location for display (e.g., 'New York, United States')."""
        if self.city and self.country:
            return f"{self.city}, {self.country}"
        return self.country or self.city


@lru_cache(maxsize=1000)
def _cached_lookup(ip: str) -> GeoLocation | None:
    """
    Cached IP geolocation lookup.

    Uses LRU cache to avoid repeated API calls for the same IP.
    Cache is per-Lambda instance, cleared on cold start.
    """
    try:
        with httpx.Client(timeout=IP_API_TIMEOUT) as client:
            response = client.get(IP_API_URL.format(ip=ip))
            response.raise_for_status()

            data = response.json()

            if data.get("status") == "success":
                return GeoLocation(
                    country=data.get("country"),
                    city=data.get("city"),
                )

            # API returned fail status (private IP, reserved range, etc.)
            logger.debug(f"IP API returned non-success for {ip}: {data.get('message')}")
            return None

    except httpx.TimeoutException:
        logger.debug(f"IP geolocation timeout for {ip}")
        return None
    except httpx.HTTPError as e:
        logger.debug(f"IP geolocation HTTP error for {ip}: {e}")
        return None
    except Exception as e:
        logger.warning(f"IP geolocation unexpected error for {ip}: {e}")
        return None


def _is_valid_public_ip(ip: str) -> bool:
    """Check if IP is valid for geolocation lookup."""
    if not ip or ip in ("Unknown", "127.0.0.1", "::1", "localhost"):
        return False
    # Skip private IPv4 ranges
    if ip.startswith(("10.", "172.", "192.168.", "169.254.")):
        return False
    return True


def get_geolocation(ip: str) -> GeoLocation | None:
    """
    Get full geolocation data from IP address.

    Args:
        ip: IP address (IPv4 or IPv6)

    Returns:
        GeoLocation object or None if lookup fails
    """
    if not _is_valid_public_ip(ip):
        return None
    return _cached_lookup(ip)


def get_location_from_ip(ip: str) -> str | None:
    """
    Get location string from IP address.

    Args:
        ip: IP address (IPv4 or IPv6)

    Returns:
        Location string like "New York, United States" or None if lookup fails
    """
    geo = get_geolocation(ip)
    return geo.display_location if geo else None


def clear_cache() -> None:
    """Clear the location cache (for testing)."""
    _cached_lookup.cache_clear()
