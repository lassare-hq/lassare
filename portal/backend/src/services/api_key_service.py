"""
API Key Service

Business logic for API key generation, validation, and management.

Key Generation Format (per data-model.md Entity #6):
- Format: lsk_{64 random alphanumeric characters}
- Example: lsk_AbCdEf1234567890AbCdEf1234567890AbCdEf1234567890AbCdEf123456
- Total length: 68 characters (lsk_ prefix + 64 random chars)

Security (per data-model.md):
- Full key hashed with bcrypt (cost factor 12, ~100ms per hash) before storage
- Only key prefix (first 8 chars, e.g., "lsk_abc1") shown in UI
- Actual key shown ONCE on creation
- Gateway validates via GSI1 prefix lookup + bcrypt verification + in-memory cache
"""

import logging
import secrets
import string
from datetime import UTC, datetime

import bcrypt
from portal.backend.src.models.api_key import APIKey
from portal.backend.src.repositories.api_key_repo import APIKeyRepository

logger = logging.getLogger(__name__)

# Alphanumeric characters for key generation
ALPHANUM_CHARS = string.ascii_letters + string.digits  # a-zA-Z0-9

# bcrypt cost factor (12 = ~100ms per hash, good balance of security vs performance)
# Gateway uses in-memory caching to avoid repeated bcrypt on every request
BCRYPT_COST_FACTOR = 12


class APIKeyService:
    """Service for API key generation and validation"""

    def __init__(self, repository: APIKeyRepository | None = None):
        self.repo = repository or APIKeyRepository()

    def generate_key(
        self,
        company_id: str,
        name: str | None = None,
        description: str | None = None,
        environment: str = "all",
        created_by: str | None = None,
        expires_in_days: int | None = None,
    ) -> tuple[APIKey, str]:
        """
        Generate new API key.

        Per data-model.md:
        - Format: lsk_{64 random alphanumeric characters}
        - bcrypt hash stored in DynamoDB (cost factor 12)
        - Plaintext key returned ONCE (never stored)
        - Gateway validates via GSI1 prefix lookup + bcrypt verification

        Args:
            company_id: Company ID
            name: Optional human-readable key name
            description: Optional description of key purpose
            environment: Environment scope (staging/production/all)
            created_by: User ID who created this key
            expires_in_days: Optional expiration in days (max 365)

        Returns:
            Tuple of (APIKey model with bcrypt hash, plaintext key for user to save)
        """
        # Generate 64 random alphanumeric characters
        random_part = "".join(secrets.choice(ALPHANUM_CHARS) for _ in range(64))

        # Format: lsk_{64 random chars}
        plaintext_key = f"lsk_{random_part}"

        # Extract prefix (first 8 chars for UI display, e.g., "lsk_abc1")
        key_prefix = plaintext_key[:8]

        # Hash key with bcrypt for secure storage (cost factor 12 = ~100ms)
        # bcrypt includes salt automatically
        salt = bcrypt.gensalt(rounds=BCRYPT_COST_FACTOR)
        hashed_key = bcrypt.hashpw(plaintext_key.encode("utf-8"), salt).decode("utf-8")

        # Generate key_id (UUID-like identifier)
        key_id = f"key_{secrets.token_urlsafe(16)}"

        # Calculate expiration if specified
        expires_at = None
        if expires_in_days:
            from datetime import timedelta
            expires_at = (datetime.now(UTC) + timedelta(days=expires_in_days)).isoformat()

        # Create model
        api_key = APIKey(
            key_id=key_id,
            company_id=company_id,
            hashed_key=hashed_key,  # bcrypt hash (includes salt)
            key_prefix=key_prefix,  # First 8 chars for UI
            name=name,
            description=description,
            environment=environment,
            created_by=created_by,
            expires_at=expires_at,
            created_at=datetime.now(UTC).isoformat(),  # ISO 8601 string
            status="active",  # Default status
        )

        # Save to database
        created_key = self.repo.create(api_key)

        logger.info(
            f"Generated API key: {key_id}",
            extra={
                "company_id": company_id,
                "key_id": key_id,
                "key_prefix": key_prefix,
                "environment": environment,
                "created_by": created_by,
            }
        )

        # Return model + plaintext key (ONLY time user sees full key)
        return created_key, plaintext_key

    def validate_key(self, plaintext_key: str) -> APIKey | None:
        """
        Validate API key using prefix lookup + bcrypt verification.

        NOTE: This method is for Portal-side validation. Gateway uses
        src/shared/api_key_validation.py with in-memory caching for performance.

        Workflow (per data-model.md):
        1. Extract prefix (first 8 chars)
        2. Query DynamoDB GSI1 by prefix
        3. Verify full key with bcrypt (constant-time comparison)
        4. Check status (must be "active", not "revoked")
        5. Update last_used_at timestamp

        Args:
            plaintext_key: Full API key from request header (e.g., "lsk_abc123...")

        Returns:
            APIKey if valid and active, None otherwise
        """
        try:
            # Validate format
            if not plaintext_key.startswith("lsk_") or len(plaintext_key) != 68:
                logger.warning("Invalid API key format")
                return None

            # Extract prefix for GSI1 lookup
            key_prefix = plaintext_key[:8]

            # Query by prefix via GSI1 (APIKeyPrefixLookup)
            api_key = self.repo.get_by_prefix(key_prefix)
            if not api_key:
                logger.warning(f"API key not found for prefix: {key_prefix}")
                return None

            # Verify full key with bcrypt (constant-time comparison)
            if not bcrypt.checkpw(plaintext_key.encode("utf-8"), api_key.hashed_key.encode("utf-8")):
                logger.warning(f"API key hash mismatch for key_id: {api_key.key_id}")
                return None

            # Check if active (status must be "active", not "revoked")
            if api_key.status != "active":
                logger.warning(f"API key not active: {api_key.key_id} (status: {api_key.status})")
                return None

            # Update last_used_at (async, non-blocking)
            self.repo.update_last_used(api_key.company_id, api_key.key_id)

            logger.info(
                f"API key validated: {api_key.key_id}",
                extra={"company_id": api_key.company_id}
            )

            return api_key

        except Exception as e:
            logger.error(f"API key validation error: {e}", exc_info=True)
            return None

    def list_keys(self, company_id: str, active_only: bool = True) -> list[APIKey]:
        """
        List all API keys for a company.

        Args:
            company_id: Company ID
            active_only: Only return active keys (default: True)

        Returns:
            List of API keys (plaintext keys never returned)
        """
        return self.repo.list_by_company(company_id, active_only)

    def get_key(self, company_id: str, key_id: str) -> APIKey | None:
        """
        Get API key by ID.

        Args:
            company_id: Company ID
            key_id: Key ID

        Returns:
            APIKey if found, None otherwise
        """
        return self.repo.get_by_id(company_id, key_id)

    def revoke_key(self, company_id: str, key_id: str, reason: str | None = None) -> None:
        """
        Revoke an API key (cannot un-revoke per data-model.md).

        Args:
            company_id: Company ID
            key_id: Key ID
            reason: Optional reason for revocation

        Raises:
            ValueError: If key not found
        """
        self.repo.revoke(company_id, key_id, reason)

        logger.info(
            f"Revoked API key: {key_id}",
            extra={"company_id": company_id, "key_id": key_id, "reason": reason}
        )
