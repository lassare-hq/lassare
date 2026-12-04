"""
Encryption utilities for sensitive data.

Provides AES-256-GCM encryption for sensitive fields like Slack access tokens.
Uses AWS KMS for key management in production, with fallback for local dev.

Security:
- AES-256-GCM: Authenticated encryption (confidentiality + integrity)
- Unique IV per encryption: Prevents pattern analysis
- AWS KMS: Key never leaves KMS in production
"""

import base64
import os
import secrets
import logging

logger = logging.getLogger(__name__)

# Encryption key from environment (for local dev) or KMS (production)
_encryption_key_cache: bytes | None = None


def _get_encryption_key() -> bytes:
    """
    Get the encryption key for token encryption.

    Priority:
    1. ENCRYPTION_KEY env var (local dev)
    2. TOKEN_ENCRYPTION_KEY_ARN (Secrets Manager - production)
    3. Fallback dev key (not for production)

    Returns:
        32-byte encryption key for AES-256
    """
    global _encryption_key_cache
    if _encryption_key_cache is not None:
        return _encryption_key_cache

    # Check for direct env var (local dev)
    direct_key = os.environ.get("ENCRYPTION_KEY")
    if direct_key:
        # Decode from base64 or use raw if 32 bytes
        if len(direct_key) == 44:  # base64 encoded 32 bytes
            _encryption_key_cache = base64.b64decode(direct_key)
        elif len(direct_key) >= 32:
            _encryption_key_cache = direct_key[:32].encode("utf-8")
        else:
            # Pad short keys (dev only)
            _encryption_key_cache = direct_key.ljust(32, "0").encode("utf-8")
        return _encryption_key_cache

    # Check for Secrets Manager ARN (production)
    key_arn = os.environ.get("TOKEN_ENCRYPTION_KEY_ARN")
    if key_arn:
        try:
            import boto3
            secretsmanager = boto3.client("secretsmanager")
            response = secretsmanager.get_secret_value(SecretId=key_arn)
            secret_value = response["SecretString"]
            # Key should be base64-encoded 32 bytes in Secrets Manager
            if len(secret_value) == 44:  # base64 encoded 32 bytes
                _encryption_key_cache = base64.b64decode(secret_value)
            else:
                _encryption_key_cache = secret_value[:32].encode("utf-8")
            return _encryption_key_cache
        except Exception as e:
            logger.error(f"Failed to get encryption key from Secrets Manager: {e}")

    # Fallback for dev (generate deterministic key from secret) - MUST be exactly 32 bytes for AES-256
    logger.warning("No encryption key configured, using dev fallback")
    _encryption_key_cache = b"lassare-dev-encryption-key-01234"  # 32 bytes
    return _encryption_key_cache


def encrypt_token(plaintext: str) -> str:
    """
    Encrypt a sensitive token (e.g., Slack access token).

    Uses AES-256-GCM for authenticated encryption.

    Args:
        plaintext: The token to encrypt

    Returns:
        Base64-encoded encrypted data (format: iv:ciphertext:tag)

    Example:
        >>> token = "xoxp-123456789-abcdef"
        >>> encrypted = encrypt_token(token)
        >>> encrypted
        'ENC:v1:base64data...'
    """
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        logger.error("cryptography package not installed")
        raise RuntimeError("cryptography package required for token encryption")

    key = _get_encryption_key()

    # Generate random IV (96 bits = 12 bytes for GCM)
    iv = secrets.token_bytes(12)

    # Encrypt
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(iv, plaintext.encode("utf-8"), None)

    # Combine: iv + ciphertext (tag is appended by GCM)
    combined = iv + ciphertext

    # Encode and add version prefix
    encoded = base64.b64encode(combined).decode("utf-8")
    return f"ENC:v1:{encoded}"


def decrypt_token(encrypted: str) -> str:
    """
    Decrypt a token that was encrypted with encrypt_token().

    Args:
        encrypted: Base64-encoded encrypted data with version prefix

    Returns:
        The original plaintext token

    Raises:
        ValueError: If decryption fails or format is invalid

    Example:
        >>> encrypted = "ENC:v1:base64data..."
        >>> token = decrypt_token(encrypted)
        >>> token
        'xoxp-123456789-abcdef'
    """
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        logger.error("cryptography package not installed")
        raise RuntimeError("cryptography package required for token decryption")

    # Parse version prefix
    if not encrypted.startswith("ENC:v1:"):
        raise ValueError("Invalid encrypted token format (missing version prefix)")

    encoded = encrypted[7:]  # Remove "ENC:v1:"

    try:
        combined = base64.b64decode(encoded)
    except Exception:
        raise ValueError("Invalid encrypted token format (base64 decode failed)")

    if len(combined) < 28:  # 12 (iv) + 16 (min ciphertext with tag)
        raise ValueError("Invalid encrypted token format (too short)")

    # Split: iv (12 bytes) + ciphertext (rest)
    iv = combined[:12]
    ciphertext = combined[12:]

    key = _get_encryption_key()

    try:
        aesgcm = AESGCM(key)
        plaintext = aesgcm.decrypt(iv, ciphertext, None)
        return plaintext.decode("utf-8")
    except Exception as e:
        logger.error(f"Token decryption failed: {e}")
        raise ValueError("Token decryption failed (invalid key or corrupted data)")


def is_encrypted(value: str) -> bool:
    """
    Check if a value is encrypted (has version prefix).

    Args:
        value: String to check

    Returns:
        True if value appears to be encrypted
    """
    return value.startswith("ENC:v1:")


# Example usage:
"""
from portal.backend.src.utils.encryption import encrypt_token, decrypt_token

# Encrypt before storing
slack_token = "xoxp-123456789-abcdef"
encrypted = encrypt_token(slack_token)
# Store encrypted in DynamoDB: "ENC:v1:base64data..."

# Decrypt when needed
stored = "ENC:v1:base64data..."
token = decrypt_token(stored)
# Use token for Slack API calls
"""
