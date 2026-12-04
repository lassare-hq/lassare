"""
API Key Model

Represents an API key for authentication and environment access control.

Table Design (DynamoDB):
- PK: COMPANY#{company_id}
- SK: APIKEY#{key_id}
- GSI1 (APIKeyPrefixLookup): PK=apikey#{key_prefix}, SK=METADATA (for fast lookup during auth)
- GSI2 (APIKeyHashLookup): DEPRECATED - PK=APIKEY#{key_hash}, SK=METADATA (legacy)

Per data-model.md Entity #6 and API Conventions:
- Dual format support: Field aliases enable both camelCase (API) and snake_case (Python)
- Status enum: "active" | "revoked" (cannot un-revoke, create new key instead)
- Key security: Actual key shown ONCE on creation, only bcrypt hash stored
- Key format: lsk_{64 random alphanumeric characters}
- Gateway validates via GSI1 prefix lookup + bcrypt verification
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class APIKeyStatus(str, Enum):
    """API Key status enumeration"""

    ACTIVE = "active"
    REVOKED = "revoked"


class APIKey(BaseModel):
    """
    API Key model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    Internal Python code uses snake_case, external API accepts/returns camelCase.
    """

    # Core identifiers
    key_id: str = Field(
        ...,
        alias="keyId",
        description="Unique key identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )

    # Key security (per data-model.md)
    hashed_key: str = Field(
        ...,
        alias="hashedKey",
        description="bcrypt hash of full API key ($2b$12$...) for secure validation",
    )
    key_prefix: str = Field(
        ...,
        alias="keyPrefix",
        description="First 8 chars of key for UI display (e.g., 'lsk_abc1...')",
        max_length=12,
    )
    # DEPRECATED: SHA-256 hash (kept for backward compatibility with existing keys)
    key_hash: str | None = Field(
        None,
        alias="keyHash",
        description="DEPRECATED: SHA-256 hash of full API key (legacy, use hashed_key instead)",
    )

    # Metadata
    name: str | None = Field(
        None,
        min_length=1,
        max_length=100,
        description="Human-readable key name (e.g., 'Production Key', 'CI/CD Key')",
    )
    description: str | None = Field(
        None,
        max_length=500,
        description="Optional description of key purpose",
    )
    environment: str = Field(
        "all",
        description="Environment access scope (staging/production/all)",
    )
    created_by: str | None = Field(
        None,
        alias="createdBy",
        description="User ID who created this key",
    )
    expires_at: str | None = Field(
        None,
        alias="expiresAt",
        description="Expiration timestamp (ISO 8601), null = never expires",
    )

    # Timestamps
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="Creation timestamp (ISO 8601)",
    )
    last_used_at: str | None = Field(
        None,
        alias="lastUsedAt",
        description="Last usage timestamp (ISO 8601)",
    )

    # Status and revocation
    status: Literal["active", "revoked"] = Field(
        "active",
        description="Key status (cannot un-revoke, create new key instead)",
    )
    revoked_at: str | None = Field(
        None,
        alias="revokedAt",
        description="Revocation timestamp (ISO 8601)",
    )
    revoked_reason: str | None = Field(
        None,
        alias="revokedReason",
        max_length=500,
        description="Reason for revocation",
    )

    # Personal API key fields
    user_id: str | None = Field(
        None,
        alias="userId",
        description="User ID for personal API keys (user-scoped)",
    )
    is_personal: bool = Field(
        False,
        alias="isPersonal",
        description="Whether this is a personal API key (for MCP ask tool)",
    )
    scopes: list[str] = Field(
        default_factory=list,
        description="Permission scopes (e.g., ['questions:write'])",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "keyId": "key_abc123xyz789def",
                    "companyId": "comp_test123",
                    "hashedKey": "$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/X4.K2j8ua0O7QjMeO",
                    "keyPrefix": "lsk_abc1",
                    "name": "Production API Key",
                    "environment": "all",
                    "createdAt": "2025-01-11T00:00:00Z",
                    "lastUsedAt": "2025-01-11T12:00:00Z",
                    "status": "active",
                }
            ]
        }
