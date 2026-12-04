"""
Slack Workspace Authorization Model

SlackWorkspaceAuth model for tracking Slack workspace authorization status.

Tracks:
- Workspace authorization (active/deauthorized)
- Bot tokens and signing secrets (stored in AWS Secrets Manager)
- Deauthorization events (app_uninstalled)
- Reauthorization flow

Slack workspace deauthorization handling
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class AuthStatus(str, Enum):
    """Slack workspace authorization status."""

    ACTIVE = "active"
    DEAUTHORIZED = "deauthorized"


@dataclass
class SlackWorkspaceAuth:
    """
    Model for Slack workspace authorization.

    Attributes:
        workspace_id: Slack workspace ID (e.g., T1234567890)
        company_id: Lassare company ID (for multi-tenancy)
        auth_status: Authorization status (active/deauthorized)
        app_id: Slack app ID (e.g., A1234567890)
        bot_token_arn: AWS Secrets Manager ARN for bot token
        signing_secret_arn: AWS Secrets Manager ARN for signing secret
        deauthorized_at: When workspace was deauthorized (if applicable)
        reauthorized_at: When workspace was reauthorized (if applicable)
        last_event: Last event received from this workspace
        created_at: When authorization was first created
    """

    workspace_id: str
    company_id: str
    auth_status: AuthStatus
    app_id: str
    bot_token_arn: str
    signing_secret_arn: str
    created_at: datetime

    # Optional fields
    team_name: str | None = None
    deauthorized_at: datetime | None = None
    reauthorized_at: datetime | None = None
    last_event: str | None = None

    # DynamoDB keys
    pk: str | None = None
    sk: str | None = None

    def __post_init__(self):
        """Generate DynamoDB keys if not provided."""
        if self.pk is None:
            self.pk = f"SLACK#{self.workspace_id}"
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
            "GSI1SK": f"SLACK_AUTH#{self.workspace_id}",
            "workspace_id": self.workspace_id,
            "company_id": self.company_id,
            "auth_status": self.auth_status.value,
            "app_id": self.app_id,
            "bot_token_arn": self.bot_token_arn,
            "signing_secret_arn": self.signing_secret_arn,
            "created_at": self.created_at.isoformat(),
            "entity_type": "SLACK_WORKSPACE_AUTH",
        }

        # Add optional fields if present
        if self.team_name:
            item["team_name"] = self.team_name
        if self.deauthorized_at:
            item["deauthorized_at"] = self.deauthorized_at.isoformat()
        if self.reauthorized_at:
            item["reauthorized_at"] = self.reauthorized_at.isoformat()
        if self.last_event:
            item["last_event"] = self.last_event

        return item

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "SlackWorkspaceAuth":
        """
        Create SlackWorkspaceAuth from DynamoDB item.

        Args:
            item: DynamoDB item dict

        Returns:
            SlackWorkspaceAuth instance
        """
        return cls(
            pk=item["PK"],
            sk=item["SK"],
            workspace_id=item["workspace_id"],
            company_id=item["company_id"],
            auth_status=AuthStatus(item["auth_status"]),
            app_id=item["app_id"],
            bot_token_arn=item["bot_token_arn"],
            signing_secret_arn=item["signing_secret_arn"],
            created_at=datetime.fromisoformat(item["created_at"]),
            team_name=item.get("team_name"),
            deauthorized_at=datetime.fromisoformat(item["deauthorized_at"]) if "deauthorized_at" in item else None,
            reauthorized_at=datetime.fromisoformat(item["reauthorized_at"]) if "reauthorized_at" in item else None,
            last_event=item.get("last_event"),
        )

    def is_active(self) -> bool:
        """Check if workspace is currently authorized."""
        return self.auth_status == AuthStatus.ACTIVE

    def is_deauthorized(self) -> bool:
        """Check if workspace is deauthorized."""
        return self.auth_status == AuthStatus.DEAUTHORIZED

    def mark_deauthorized(self) -> None:
        """
        Mark workspace as deauthorized.

        Called when app_uninstalled event is received.
        """
        self.auth_status = AuthStatus.DEAUTHORIZED
        self.deauthorized_at = datetime.utcnow()

    def mark_reauthorized(self) -> None:
        """
        Mark workspace as reauthorized.

        Called when workspace re-installs the app.
        """
        self.auth_status = AuthStatus.ACTIVE
        self.reauthorized_at = datetime.utcnow()
        # Clear deauthorization timestamp
        self.deauthorized_at = None
