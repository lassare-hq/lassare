"""
AWS Secrets Manager Utility

Provides:
- Retrieve secrets from AWS Secrets Manager
- Caching with TTL to reduce API calls
- Error handling and logging

Used by:
- Slack signature verification
- Slack workspace auth tokens
"""

import json
import logging
from datetime import datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class SecretsCache:
    """
    In-memory cache for secrets with TTL.

    Reduces AWS Secrets Manager API calls and costs.
    """

    def __init__(self, ttl_seconds: int = 300):
        """
        Initialize secrets cache.

        Args:
            ttl_seconds: Time-to-live in seconds (default: 5 minutes)
        """
        self.ttl_seconds = ttl_seconds
        self._cache: dict[str, tuple[Any, datetime]] = {}

    def get(self, key: str) -> Any | None:
        """
        Get cached secret.

        Args:
            key: Secret name

        Returns:
            Cached value if not expired, None otherwise
        """
        if key not in self._cache:
            return None

        value, cached_at = self._cache[key]
        age = (datetime.utcnow() - cached_at).total_seconds()

        if age > self.ttl_seconds:
            # Expired
            del self._cache[key]
            return None

        return value

    def set(self, key: str, value: Any):
        """
        Cache secret.

        Args:
            key: Secret name
            value: Secret value
        """
        self._cache[key] = (value, datetime.utcnow())

    def invalidate(self, key: str):
        """
        Invalidate cached secret.

        Args:
            key: Secret name
        """
        if key in self._cache:
            del self._cache[key]


# Global secrets cache
_secrets_cache = SecretsCache(ttl_seconds=300)


def get_secret(secret_name: str, use_cache: bool = True, parse_json: bool = False) -> str:
    """
    Retrieve secret from AWS Secrets Manager.

    Args:
        secret_name: Name of the secret in Secrets Manager
        use_cache: Whether to use in-memory cache (default: True)
        parse_json: Whether to parse secret value as JSON (default: False)

    Returns:
        Secret value (string or dict if parse_json=True)

    Raises:
        ClientError: If unable to retrieve secret
    """
    # Check cache
    if use_cache:
        cached_value = _secrets_cache.get(secret_name)
        if cached_value is not None:
            logger.debug(f"Retrieved secret '{secret_name}' from cache")
            return cached_value

    # Retrieve from Secrets Manager
    settings = get_settings()

    try:
        secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)

        response = secrets_client.get_secret_value(SecretId=secret_name)

        # Get secret value
        if "SecretString" in response:
            secret_value = response["SecretString"]
        elif "SecretBinary" in response:
            secret_value = response["SecretBinary"].decode("utf-8")
        else:
            raise ValueError(f"Secret '{secret_name}' has no value")

        # Parse JSON if requested
        if parse_json:
            secret_value = json.loads(secret_value)

        # Cache the value
        if use_cache:
            _secrets_cache.set(secret_name, secret_value)

        logger.info(f"Retrieved secret '{secret_name}' from Secrets Manager", extra={"secret_name": secret_name})

        return secret_value

    except ClientError as e:
        error_code = e.response["Error"]["Code"]

        if error_code == "ResourceNotFoundException":
            logger.error(
                f"Secret '{secret_name}' not found in Secrets Manager",
                extra={"secret_name": secret_name, "error_code": error_code},
            )
        elif error_code == "InvalidRequestException":
            logger.error(
                f"Invalid request for secret '{secret_name}'",
                extra={"secret_name": secret_name, "error_code": error_code},
            )
        elif error_code == "InvalidParameterException":
            logger.error(
                f"Invalid parameter for secret '{secret_name}'",
                extra={"secret_name": secret_name, "error_code": error_code},
            )
        elif error_code == "DecryptionFailure":
            logger.error(
                f"Decryption failed for secret '{secret_name}'",
                extra={"secret_name": secret_name, "error_code": error_code},
            )
        elif error_code == "InternalServiceError":
            logger.error(
                f"AWS Secrets Manager internal error for secret '{secret_name}'",
                extra={"secret_name": secret_name, "error_code": error_code},
            )
        else:
            logger.error(
                f"Unexpected error retrieving secret '{secret_name}': {error_code}",
                extra={"secret_name": secret_name, "error_code": error_code},
                exc_info=True,
            )

        raise


def get_secret_arn_value(secret_arn: str, use_cache: bool = True, parse_json: bool = False) -> str:
    """
    Retrieve secret from AWS Secrets Manager using ARN.

    Args:
        secret_arn: ARN of the secret
        use_cache: Whether to use in-memory cache (default: True)
        parse_json: Whether to parse secret value as JSON (default: False)

    Returns:
        Secret value (string or dict if parse_json=True)

    Raises:
        ClientError: If unable to retrieve secret
    """
    # ARN format: arn:aws:secretsmanager:region:account-id:secret:name-xxxxx
    # Extract secret name from ARN for caching
    secret_name = secret_arn.split(":")[-1]

    # Check cache
    if use_cache:
        cached_value = _secrets_cache.get(secret_name)
        if cached_value is not None:
            logger.debug(f"Retrieved secret '{secret_name}' from cache (ARN)")
            return cached_value

    # Retrieve from Secrets Manager using ARN
    settings = get_settings()

    try:
        secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)

        response = secrets_client.get_secret_value(SecretId=secret_arn)

        # Get secret value
        if "SecretString" in response:
            secret_value = response["SecretString"]
        elif "SecretBinary" in response:
            secret_value = response["SecretBinary"].decode("utf-8")
        else:
            raise ValueError(f"Secret with ARN '{secret_arn}' has no value")

        # Parse JSON if requested
        if parse_json:
            secret_value = json.loads(secret_value)

        # Cache the value
        if use_cache:
            _secrets_cache.set(secret_name, secret_value)

        logger.info(
            "Retrieved secret from Secrets Manager using ARN",
            extra={"secret_arn": secret_arn[:50] + "..."},  # Truncate for logging
        )

        return secret_value

    except ClientError as e:
        logger.error(
            f"Failed to retrieve secret using ARN: {e}",
            extra={"secret_arn": secret_arn[:50] + "...", "error_code": e.response["Error"]["Code"]},
            exc_info=True,
        )
        raise


def invalidate_secret_cache(secret_name: str):
    """
    Invalidate cached secret (force refresh on next get).

    Args:
        secret_name: Name of the secret to invalidate
    """
    _secrets_cache.invalidate(secret_name)
    logger.info(f"Invalidated cache for secret '{secret_name}'")
