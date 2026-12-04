"""
Log Verbosity Control Utility

Verbosity check in connectors.

Provides helper functions to check log verbosity levels for companies.
Verbosity is controlled per-company via the `log_verbosity` setting in CompanySettings.

Verbosity Levels:
- "minimal": Only errors (for production companies that want minimal logging)
- "standard": Errors + summary (default, balanced logging)
- "verbose": Full debug details (for troubleshooting)

Usage in connectors:
    from src.utils.log_verbosity import get_log_verbosity, should_log

    verbosity = get_log_verbosity(company_id)
    if should_log("summary", verbosity):
        logger.info(...)
"""

import logging
import os
from enum import Enum
from functools import lru_cache
from typing import Any

logger = logging.getLogger(__name__)


class LogVerbosity(str, Enum):
    """Log verbosity levels."""

    MINIMAL = "minimal"  # Only errors
    STANDARD = "standard"  # Errors + summary (default)
    VERBOSE = "verbose"  # Full debug details


# Default verbosity when setting is not found
DEFAULT_VERBOSITY = LogVerbosity.STANDARD

# Environment variable override (useful for debugging specific environments)
ENV_VERBOSITY_OVERRIDE = os.environ.get("LOG_VERBOSITY_OVERRIDE")


def get_log_verbosity(company_id: str | None) -> LogVerbosity:
    """
    Get log verbosity level for a company.

    Checks (in order):
    1. Environment variable override (LOG_VERBOSITY_OVERRIDE)
    2. Company settings log_verbosity field
    3. Default to "standard"

    Args:
        company_id: Company ID to check settings for (can be None)

    Returns:
        LogVerbosity enum value
    """
    # Check environment override first (useful for debugging)
    if ENV_VERBOSITY_OVERRIDE:
        try:
            return LogVerbosity(ENV_VERBOSITY_OVERRIDE.lower())
        except ValueError:
            logger.warning(f"Invalid LOG_VERBOSITY_OVERRIDE value: {ENV_VERBOSITY_OVERRIDE}")

    # If no company_id, return default
    if not company_id:
        return DEFAULT_VERBOSITY

    # Try to get from company settings (with caching)
    return _get_company_verbosity_cached(company_id)


@lru_cache(maxsize=100)
def _get_company_verbosity_cached(company_id: str) -> LogVerbosity:
    """
    Get company verbosity with LRU caching.

    Cache reduces DynamoDB reads for frequently accessed companies.
    Cache TTL is controlled by Lambda lifecycle (cleared on cold start).

    Args:
        company_id: Company ID

    Returns:
        LogVerbosity for the company
    """
    try:
        from src.repositories.settings_repo import CompanySettingsRepository

        repo = CompanySettingsRepository()
        settings = repo.get(company_id)

        # Check if log_verbosity field exists (T314a will add this)
        # For now, use getattr with fallback since field doesn't exist yet
        verbosity_value = getattr(settings, "log_verbosity", None)

        if verbosity_value:
            try:
                return LogVerbosity(verbosity_value.lower())
            except ValueError:
                logger.warning(
                    f"Invalid log_verbosity value for company {company_id}: {verbosity_value}"
                )

        return DEFAULT_VERBOSITY

    except Exception as e:
        # Don't fail logging due to settings lookup failure
        logger.debug(f"Could not get log_verbosity for {company_id}: {e}")
        return DEFAULT_VERBOSITY


def clear_verbosity_cache() -> None:
    """Clear the verbosity cache (useful for testing or after settings update)."""
    _get_company_verbosity_cached.cache_clear()


def should_log(log_level: str, verbosity: LogVerbosity) -> bool:
    """
    Check if a log level should be logged based on verbosity.

    Log levels and when they're logged:
    - "error": Always logged (all verbosity levels)
    - "warning": Logged for standard and verbose
    - "summary": Logged for standard and verbose (key events like delivery success)
    - "detail": Logged only for verbose (request/response bodies, timing details)
    - "debug": Logged only for verbose

    Args:
        log_level: The type of log ("error", "warning", "summary", "detail", "debug")
        verbosity: The company's verbosity setting

    Returns:
        True if this log should be emitted

    Example:
        if should_log("summary", verbosity):
            logger.info(json.dumps({"log_type": "outbound_request", ...}))

        if should_log("detail", verbosity):
            logger.debug(f"Full request body: {body}")
    """
    # Errors are always logged
    if log_level == "error":
        return True

    # Warnings logged for standard and verbose
    if log_level == "warning":
        return verbosity in (LogVerbosity.STANDARD, LogVerbosity.VERBOSE)

    # Summary logs (delivery success, key events) for standard and verbose
    if log_level == "summary":
        return verbosity in (LogVerbosity.STANDARD, LogVerbosity.VERBOSE)

    # Detail and debug logs only for verbose
    if log_level in ("detail", "debug"):
        return verbosity == LogVerbosity.VERBOSE

    # Unknown log level - default to logging
    return True


def log_with_verbosity(
    logger_instance: logging.Logger,
    log_level: str,
    verbosity: LogVerbosity,
    message: str,
    extra: dict[str, Any] | None = None,
) -> None:
    """
    Log a message if verbosity allows.

    Convenience function that combines should_log check with actual logging.

    Args:
        logger_instance: Logger to use
        log_level: Log level type ("error", "warning", "summary", "detail", "debug")
        verbosity: Company's verbosity setting
        message: Log message
        extra: Extra context for structured logging
    """
    if not should_log(log_level, verbosity):
        return

    # Map log_level to Python logging level
    level_map = {
        "error": logging.ERROR,
        "warning": logging.WARNING,
        "summary": logging.INFO,
        "detail": logging.DEBUG,
        "debug": logging.DEBUG,
    }

    python_level = level_map.get(log_level, logging.INFO)
    logger_instance.log(python_level, message, extra=extra or {})
