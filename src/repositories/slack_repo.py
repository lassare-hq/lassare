"""
Slack Workspace Authorization Repository

Repository for SlackWorkspaceAuth model.

Provides:
- create: Store new workspace authorization
- get: Retrieve auth by workspace_id
- delete: Remove workspace auth record
- mark_reauthorized: Update workspace back to active status
- list_by_company: Query all workspaces for a company (GSI1)

Multi-tenancy:
- All queries filtered by company_id
- GSI1 enables efficient company-wide queries
"""

import logging
from datetime import datetime

import boto3
from botocore.exceptions import ClientError

from src.models.slack_auth import AuthStatus, SlackWorkspaceAuth
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class SlackWorkspaceAuthRepository:
    """Repository for managing Slack workspace authorizations."""

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def create(self, workspace_auth: SlackWorkspaceAuth) -> SlackWorkspaceAuth:
        """
        Store new Slack workspace authorization.

        Args:
            workspace_auth: SlackWorkspaceAuth instance to create

        Returns:
            Created SlackWorkspaceAuth

        Raises:
            ClientError: If DynamoDB operation fails
        """
        try:
            item = workspace_auth.to_dynamodb_item()

            self.table.put_item(Item=item)

            logger.info(
                "Created Slack workspace authorization",
                extra={
                    "workspace_id": workspace_auth.workspace_id,
                    "company_id": workspace_auth.company_id,
                    "auth_status": workspace_auth.auth_status.value,
                },
            )

            return workspace_auth

        except ClientError as e:
            logger.error(
                f"Failed to create Slack workspace auth: {e}",
                extra={"workspace_id": workspace_auth.workspace_id, "error": str(e)},
            )
            raise

    def get(self, workspace_id: str) -> SlackWorkspaceAuth | None:
        """
        Get Slack workspace authorization by workspace_id.

        Args:
            workspace_id: Slack workspace ID

        Returns:
            SlackWorkspaceAuth if found, None otherwise
        """
        try:
            pk = f"SLACK#{workspace_id}"
            sk = "AUTH"

            response = self.table.get_item(Key={"PK": pk, "SK": sk})

            if "Item" not in response:
                return None

            return SlackWorkspaceAuth.from_dynamodb_item(response["Item"])

        except ClientError as e:
            logger.error(
                f"Failed to get Slack workspace auth: {e}", extra={"workspace_id": workspace_id, "error": str(e)}
            )
            return None

    def delete(self, workspace_id: str) -> bool:
        """
        Delete workspace auth record (app_uninstalled or workspace change).

        Args:
            workspace_id: Slack workspace ID

        Returns:
            True if deleted successfully, False otherwise
        """
        try:
            pk = f"SLACK#{workspace_id}"
            sk = "AUTH"

            self.table.delete_item(Key={"PK": pk, "SK": sk})

            logger.info(
                "Deleted Slack workspace auth", extra={"workspace_id": workspace_id}
            )

            return True

        except ClientError as e:
            logger.error(
                f"Failed to delete workspace auth: {e}", extra={"workspace_id": workspace_id, "error": str(e)}
            )
            return False

    def mark_reauthorized(self, workspace_id: str) -> SlackWorkspaceAuth | None:
        """
        Mark workspace as reauthorized (app re-installed).

        Args:
            workspace_id: Slack workspace ID

        Returns:
            Updated SlackWorkspaceAuth if successful, None otherwise
        """
        try:
            pk = f"SLACK#{workspace_id}"
            sk = "AUTH"

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET auth_status = :status, reauthorized_at = :reauth_at REMOVE deauthorized_at",
                ExpressionAttributeValues={
                    ":status": AuthStatus.ACTIVE.value,
                    ":reauth_at": datetime.utcnow().isoformat(),
                },
                ReturnValues="ALL_NEW",
            )

            logger.info("Marked Slack workspace as reauthorized", extra={"workspace_id": workspace_id})

            return SlackWorkspaceAuth.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to mark workspace as reauthorized: {e}", extra={"workspace_id": workspace_id, "error": str(e)}
            )
            return None

    def get_by_company(self, company_id: str) -> SlackWorkspaceAuth | None:
        """
        Get active Slack workspace for a company.

        For companies with multiple workspaces, returns the first active one.
        Most companies have only one Slack workspace.

        Args:
            company_id: Company ID

        Returns:
            Active SlackWorkspaceAuth if found, None otherwise
        """
        workspaces = self.list_by_company(company_id=company_id, auth_status=AuthStatus.ACTIVE, limit=1)
        return workspaces[0] if workspaces else None

    def list_by_company(
        self, company_id: str, auth_status: AuthStatus | None = None, limit: int = 100
    ) -> list[SlackWorkspaceAuth]:
        """
        List Slack workspaces for a company (GSI1 query).

        Args:
            company_id: Company ID
            auth_status: Optional filter by auth status
            limit: Maximum results to return

        Returns:
            List of SlackWorkspaceAuth records
        """
        try:
            gsi1_pk = f"COMPANY#{company_id}"

            if auth_status:
                # Query with specific auth status
                # Note: GSI1SK format is SLACK_AUTH#{workspace_id}
                # We can't filter by auth_status in the key condition
                # So we query all and filter in code
                gsi1_sk_prefix = "SLACK_AUTH#"
            else:
                gsi1_sk_prefix = "SLACK_AUTH#"

            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression="GSI1PK = :pk AND begins_with(GSI1SK, :sk_prefix)",
                ExpressionAttributeValues={
                    ":pk": gsi1_pk,
                    ":sk_prefix": gsi1_sk_prefix,
                },
                Limit=limit,
            )

            workspaces = [SlackWorkspaceAuth.from_dynamodb_item(item) for item in response.get("Items", [])]

            # Filter by auth_status if specified (deauthorized records should not
            # appear in GSI1 anymore, but filter as a safety net)
            if auth_status:
                workspaces = [w for w in workspaces if w.auth_status == auth_status]

            logger.info(
                f"Listed {len(workspaces)} Slack workspaces for company",
                extra={"company_id": company_id, "auth_status": auth_status.value if auth_status else "all"},
            )

            return workspaces

        except ClientError as e:
            logger.error(f"Failed to list Slack workspaces: {e}", extra={"company_id": company_id, "error": str(e)})
            return []

    def update_last_event(self, workspace_id: str, event_type: str) -> bool:
        """
        Update last_event field for workspace.

        Args:
            workspace_id: Slack workspace ID
            event_type: Event type (e.g., "message", "app_mention")

        Returns:
            True if updated successfully
        """
        try:
            pk = f"SLACK#{workspace_id}"
            sk = "AUTH"

            self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET last_event = :event",
                ExpressionAttributeValues={":event": event_type},
            )

            logger.debug(f"Updated last_event for workspace {workspace_id}: {event_type}")

            return True

        except ClientError as e:
            logger.error(f"Failed to update last_event: {e}", extra={"workspace_id": workspace_id, "error": str(e)})
            return False

