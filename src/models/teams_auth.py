"""
Microsoft Teams Workspace Authorization Model

TeamsWorkspaceAuth model for tracking Teams tenant authorization status.

Tracks:
- Tenant authorization (active/revoked/expired)
- Access and refresh tokens (stored in AWS Secrets Manager)
- Token expiry for automatic refresh
- Scopes granted by tenant admin

Teams integration error handling
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum


class TeamsAuthStatus(str, Enum):
    """Teams tenant authorization status."""

    ACTIVE = "active"
    REVOKED = "revoked"  # Tenant admin removed consent
    EXPIRED = "expired"  # Token expired and refresh failed


@dataclass
class TeamsWorkspaceAuth:
    """
    Model for Microsoft Teams tenant authorization.

    Note: This model is stored in the Portal table (lassare-portal-{env})
    and read by the Gateway for notification delivery.

    Attributes:
        tenant_id: Microsoft Entra (Azure AD) tenant ID (GUID)
        company_id: Lassare company ID (for multi-tenancy)
        tenant_name: Human-readable tenant name (e.g., "Contoso Ltd")
        status: Authorization status (active/revoked/expired)
        access_token_arn: AWS Secrets Manager ARN for access token
        refresh_token_arn: AWS Secrets Manager ARN for refresh token
        token_expiry: When the access token expires (UTC)
        scopes: List of granted Microsoft Graph API scopes
        authorized_by: Email of admin who authorized the app
        authorized_at: When authorization was granted
        revoked_at: When authorization was revoked (if applicable)
        last_token_refresh: When tokens were last refreshed
        created_at: When record was first created
    """

    tenant_id: str
    company_id: str
    tenant_name: str
    status: TeamsAuthStatus
    access_token_arn: str
    refresh_token_arn: str
    token_expiry: datetime
    scopes: list[str]
    authorized_by: str
    authorized_at: datetime
    created_at: datetime

    # Optional fields
    revoked_at: datetime | None = None
    last_token_refresh: datetime | None = None

    # DynamoDB keys (Portal table structure)
    pk: str | None = None
    sk: str | None = None

    def __post_init__(self):
        """Generate DynamoDB keys if not provided."""
        if self.pk is None:
            self.pk = f"TEAMS#{self.tenant_id}"
        if self.sk is None:
            self.sk = "AUTH"

    def to_dynamodb_item(self) -> dict:
        """
        Convert to DynamoDB item format.

        Returns:
            Dict suitable for DynamoDB put_item operation
        """
        item = {
            "PK": self.pk,
            "SK": self.sk,
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"TEAMS_AUTH#{self.tenant_id}",
            "tenant_id": self.tenant_id,
            "company_id": self.company_id,
            "tenant_name": self.tenant_name,
            "status": self.status.value,
            "access_token_arn": self.access_token_arn,
            "refresh_token_arn": self.refresh_token_arn,
            "token_expiry": self.token_expiry.isoformat(),
            "scopes": self.scopes,
            "authorized_by": self.authorized_by,
            "authorized_at": self.authorized_at.isoformat(),
            "created_at": self.created_at.isoformat(),
            "entity_type": "TEAMS_WORKSPACE_AUTH",
        }

        # Add optional fields if present
        if self.revoked_at:
            item["revoked_at"] = self.revoked_at.isoformat()
        if self.last_token_refresh:
            item["last_token_refresh"] = self.last_token_refresh.isoformat()

        return item

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "TeamsWorkspaceAuth":
        """
        Create TeamsWorkspaceAuth from DynamoDB item.

        Args:
            item: DynamoDB item dict

        Returns:
            TeamsWorkspaceAuth instance
        """
        return cls(
            pk=item["PK"],
            sk=item["SK"],
            tenant_id=item["tenant_id"],
            company_id=item["company_id"],
            tenant_name=item["tenant_name"],
            status=TeamsAuthStatus(item["status"]),
            access_token_arn=item["access_token_arn"],
            refresh_token_arn=item["refresh_token_arn"],
            token_expiry=datetime.fromisoformat(item["token_expiry"]),
            scopes=item.get("scopes", []),
            authorized_by=item["authorized_by"],
            authorized_at=datetime.fromisoformat(item["authorized_at"]),
            created_at=datetime.fromisoformat(item["created_at"]),
            revoked_at=datetime.fromisoformat(item["revoked_at"]) if item.get("revoked_at") else None,
            last_token_refresh=datetime.fromisoformat(item["last_token_refresh"]) if item.get("last_token_refresh") else None,
        )

    def is_active(self) -> bool:
        """Check if tenant is currently authorized."""
        return self.status == TeamsAuthStatus.ACTIVE

    def is_revoked(self) -> bool:
        """Check if tenant authorization was revoked."""
        return self.status == TeamsAuthStatus.REVOKED

    def is_expired(self) -> bool:
        """Check if token is expired."""
        return self.status == TeamsAuthStatus.EXPIRED

    def is_token_expiring_soon(self, buffer_minutes: int = 5) -> bool:
        """
        Check if access token is expiring soon and needs refresh.

        Args:
            buffer_minutes: Minutes before expiry to trigger refresh

        Returns:
            True if token should be refreshed
        """
        from datetime import timedelta

        now = datetime.now(UTC)
        expiry_threshold = self.token_expiry - timedelta(minutes=buffer_minutes)
        return now >= expiry_threshold

    def mark_revoked(self) -> None:
        """
        Mark tenant as revoked.

        Called when admin consent is removed or app is uninstalled.
        """
        self.status = TeamsAuthStatus.REVOKED
        self.revoked_at = datetime.now(UTC)

    def mark_expired(self) -> None:
        """
        Mark tenant as expired.

        Called when token refresh fails and cannot recover.
        """
        self.status = TeamsAuthStatus.EXPIRED

    def mark_reauthorized(self, token_expiry: datetime) -> None:
        """
        Mark tenant as reauthorized.

        Called when tenant re-grants admin consent.

        Args:
            token_expiry: New token expiry time
        """
        self.status = TeamsAuthStatus.ACTIVE
        self.token_expiry = token_expiry
        self.revoked_at = None

    def update_tokens(self, token_expiry: datetime) -> None:
        """
        Update token expiry after successful refresh.

        Args:
            token_expiry: New token expiry time
        """
        self.token_expiry = token_expiry
        self.last_token_refresh = datetime.now(UTC)
        # Ensure status is active after successful refresh
        if self.status == TeamsAuthStatus.EXPIRED:
            self.status = TeamsAuthStatus.ACTIVE
