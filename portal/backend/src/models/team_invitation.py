"""
TeamInvitation Model

Represents a pending invitation for a new team member.

Table Design (per data-model.md Entity #7):
- PK: COMPANY#{company_id}
- SK: INVITATION#{email}
- GSI3: PK=INVITATION#{token}, SK=METADATA (for token-based lookup)
- TTL: expires_at + 30 days (auto-delete after expiration)

Lifecycle:
- Invitation valid for 7 days
- Auto-deleted 30 days after expiration
- Status: pending → accepted | expired
"""


from pydantic import BaseModel, EmailStr, Field


class TeamInvitation(BaseModel):
    """
    TeamInvitation model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    invitation_id: str = Field(
        ...,
        alias="invitationId",
        description="Unique invitation identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )
    email: str = Field(
        ...,
        description="Invited user email address",
    )
    token: str = Field(
        ...,
        description="Secure token for email link (UUID)",
    )

    # Role and permissions
    role: str = Field(
        ...,
        description='Assigned role: "admin" | "developer" | "coder"',
        pattern="^(admin|developer|coder)$",
    )
    environment_access: list[str] = Field(
        default=[],
        alias="environmentAccess",
        description='Environment access: ["staging", "production"]. Empty for coders.',
    )

    # Invitation metadata
    invited_by: str = Field(
        ...,
        alias="invitedBy",
        description="User ID of person who sent the invitation",
    )
    inviter_email: str | None = Field(
        None,
        alias="inviterEmail",
        description="Email of person who sent the invitation (stored for display)",
    )
    invited_at: str = Field(
        ...,
        alias="invitedAt",
        description="Invitation creation timestamp (ISO 8601)",
    )
    expires_at: str = Field(
        ...,
        alias="expiresAt",
        description="Expiration timestamp (7 days from invited_at, ISO 8601)",
    )

    # Status tracking
    status: str = Field(
        default="pending",
        description='Status: "pending" | "accepted" | "expired"',
        pattern="^(pending|accepted|expired)$",
    )
    accepted_at: str | None = Field(
        None,
        alias="acceptedAt",
        description="Acceptance timestamp (ISO 8601)",
    )

    # TTL for DynamoDB auto-deletion
    ttl: int = Field(
        ...,
        description="DynamoDB TTL for auto-deletion (Unix timestamp, expires_at + 30 days)",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "invitationId": "inv_abc123xyz789",
                    "companyId": "comp_test123",
                    "email": "newdev@company.com",
                    "token": "tok_abc123xyz789abc123",
                    "role": "developer",
                    "environmentAccess": ["staging"],
                    "invitedBy": "user_admin123",
                    "invitedAt": "2025-01-11T00:00:00Z",
                    "expiresAt": "2025-01-18T00:00:00Z",  # 7 days later
                    "status": "pending",
                    "acceptedAt": None,
                    "ttl": 1740355200,  # expires_at + 30 days
                }
            ]
        }


class TeamInvitationCreateRequest(BaseModel):
    """Request model for creating a team invitation (POST /team/invitations)"""

    email: EmailStr = Field(
        ...,
        description="Email address of person to invite",
    )
    role: str = Field(
        ...,
        description='Role: "admin" | "developer" | "coder"',
        pattern="^(admin|developer|coder)$",
    )
    environment_access: list[str] = Field(
        default=[],
        alias="environmentAccess",
        description="Environment access list. Empty for coders.",
    )

    class Config:
        populate_by_name = True
