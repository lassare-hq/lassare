"""
Sanitization utilities for audit logging.

Provides functions to redact sensitive data before storing in audit logs.
"""

import re
from typing import Any

# Sensitive field patterns to sanitize at write time
SENSITIVE_FIELD_PATTERNS = [
    # Exact field names (case-insensitive)
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "id_token",
    "authorization",
    "bearer",
    "credential",
    "private_key",
    "signing_secret",
    "webhook_secret",
    "slack_token",
    "bot_token",
]

# URL patterns that might contain secrets (expanded for webhook URLs)
SENSITIVE_URL_PATTERNS = [
    r"token=[^&\s]+",
    r"secret=[^&\s]+",
    r"key=[^&\s]+",
    r"password=[^&\s]+",
    r"api_key=[^&\s]+",
    r"apikey=[^&\s]+",
    r"auth=[^&\s]+",
    r"access_token=[^&\s]+",
    r"bearer=[^&\s]+",
]


def _sanitize_value(value: Any, field_name: str = "") -> Any:
    """
    Sanitize a single value, redacting sensitive data.

    Args:
        value: The value to sanitize
        field_name: The field name (used to detect sensitive fields)

    Returns:
        Sanitized value with sensitive data redacted
    """
    # Check if field name indicates sensitive data
    field_lower = field_name.lower()
    for pattern in SENSITIVE_FIELD_PATTERNS:
        if pattern in field_lower:
            if isinstance(value, str) and len(value) > 0:
                # Show first 4 chars if long enough, otherwise just redact
                if len(value) > 8:
                    return f"{value[:4]}...REDACTED"
                return "REDACTED"
            return "REDACTED"

    # If value is a string, check for embedded secrets in URLs
    if isinstance(value, str):
        sanitized = value
        for pattern in SENSITIVE_URL_PATTERNS:
            sanitized = re.sub(
                pattern,
                lambda m: m.group(0).split("=")[0] + "=REDACTED",
                sanitized,
                flags=re.IGNORECASE,
            )
        return sanitized

    return value


def sanitize_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    """
    Recursively sanitize a details dictionary, removing sensitive data.

    This function is applied at write time to ensure no sensitive data
    (passwords, tokens, secrets, API keys) is stored in audit logs.

    Args:
        details: The details dictionary to sanitize

    Returns:
        Sanitized dictionary with sensitive values redacted
    """
    if details is None:
        return None

    if not isinstance(details, dict):
        return details

    sanitized: dict[str, Any] = {}
    for key, value in details.items():
        if isinstance(value, dict):
            # Recursively sanitize nested dicts
            sanitized[key] = sanitize_details(value)
        elif isinstance(value, list):
            # Sanitize list items
            sanitized[key] = [
                sanitize_details(item) if isinstance(item, dict) else _sanitize_value(item, key)
                for item in value
            ]
        else:
            sanitized[key] = _sanitize_value(value, key)

    return sanitized
