"""
Microsoft Teams Workspace Authorization Repository

Repository for TeamsWorkspaceAuth model.

Provides:
- get_by_tenant_id: Retrieve auth by tenant_id
- get_by_company_id: Get Teams auth for a company (GSI1)
- mark_deauthorized: Update tenant to revoked status
- mark_reauthorized: Update tenant back to active status
- update_tokens: Update token expiry after refresh

Multi-tenancy:
- All queries filtered by company_id
- GSI1 enables efficient company-wide queries

Note: Teams auth data is stored in Portal table (lassare-portal-{env})
and read by Gateway for notification delivery.
"""

import logging
import os
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

from src.models.teams_auth import TeamsAuthStatus, TeamsWorkspaceAuth
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class TeamsWorkspaceAuthRepository:
    """Repository for managing Microsoft Teams tenant authorizations."""

    def __init__(self, table_name: str | None = None):
        """
        Initialize repository with Portal DynamoDB table.

        Args:
            table_name: Optional table name override (defaults to Portal table)
        """
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)

        # Use Portal table (Teams auth is managed by Portal, read by Gateway)
        self.table_name = table_name or os.environ.get(
            "PORTAL_TABLE_NAME", settings.portal_table_name
        )
        self.table = self.dynamodb.Table(self.table_name)

    def get_by_tenant_id(self, tenant_id: str) -> TeamsWorkspaceAuth | None:
        """
        Get Teams workspace authorization by tenant_id.

        Args:
            tenant_id: Microsoft Entra tenant ID (GUID)

        Returns:
            TeamsWorkspaceAuth if found, None otherwise
        """
        try:
            pk = f"TEAMS#{tenant_id}"
            sk = "AUTH"

            response = self.table.get_item(Key={"PK": pk, "SK": sk})

            if "Item" not in response:
                logger.debug(f"Teams auth not found for tenant {tenant_id}")
                return None

            return TeamsWorkspaceAuth.from_dynamodb_item(response["Item"])

        except ClientError as e:
            logger.error(
                f"Failed to get Teams workspace auth: {e}",
                extra={"tenant_id": tenant_id, "error": str(e)},
            )
            return None

    def get_by_company_id(self, company_id: str) -> TeamsWorkspaceAuth | None:
        """
        Get active Teams workspace for a company.

        Most companies have only one Teams tenant connected.

        Args:
            company_id: Company ID

        Returns:
            Active TeamsWorkspaceAuth if found, None otherwise
        """
        workspaces = self.list_by_company(
            company_id=company_id,
            status=TeamsAuthStatus.ACTIVE,
            limit=1,
        )
        return workspaces[0] if workspaces else None

    def list_by_company(
        self,
        company_id: str,
        status: TeamsAuthStatus | None = None,
        limit: int = 100,
    ) -> list[TeamsWorkspaceAuth]:
        """
        List Teams workspaces for a company (GSI1 query).

        Args:
            company_id: Company ID
            status: Optional filter by auth status
            limit: Maximum results to return

        Returns:
            List of TeamsWorkspaceAuth records
        """
        try:
            gsi1_pk = f"COMPANY#{company_id}"
            gsi1_sk_prefix = "TEAMS_AUTH#"

            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression="GSI1PK = :pk AND begins_with(GSI1SK, :sk_prefix)",
                ExpressionAttributeValues={
                    ":pk": gsi1_pk,
                    ":sk_prefix": gsi1_sk_prefix,
                },
                Limit=limit,
            )

            workspaces = [
                TeamsWorkspaceAuth.from_dynamodb_item(item)
                for item in response.get("Items", [])
            ]

            # Filter by status if specified
            if status:
                workspaces = [w for w in workspaces if w.status == status]

            logger.info(
                f"Listed {len(workspaces)} Teams workspaces for company",
                extra={
                    "company_id": company_id,
                    "status": status.value if status else "all",
                },
            )

            return workspaces

        except ClientError as e:
            logger.error(
                f"Failed to list Teams workspaces: {e}",
                extra={"company_id": company_id, "error": str(e)},
            )
            return []

    def mark_deauthorized(self, tenant_id: str) -> TeamsWorkspaceAuth | None:
        """
        Mark tenant as revoked (admin consent removed).

        Args:
            tenant_id: Microsoft Entra tenant ID

        Returns:
            Updated TeamsWorkspaceAuth if successful, None otherwise
        """
        try:
            pk = f"TEAMS#{tenant_id}"
            sk = "AUTH"

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET #status = :status, revoked_at = :revoked_at",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": TeamsAuthStatus.REVOKED.value,
                    ":revoked_at": datetime.now(UTC).isoformat(),
                },
                ReturnValues="ALL_NEW",
            )

            logger.warning(
                "Marked Teams tenant as revoked",
                extra={"tenant_id": tenant_id},
            )

            return TeamsWorkspaceAuth.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to mark tenant as deauthorized: {e}",
                extra={"tenant_id": tenant_id, "error": str(e)},
            )
            return None

    def mark_reauthorized(
        self, tenant_id: str, token_expiry: datetime
    ) -> TeamsWorkspaceAuth | None:
        """
        Mark tenant as reauthorized (admin consent re-granted).

        Args:
            tenant_id: Microsoft Entra tenant ID
            token_expiry: New token expiry time

        Returns:
            Updated TeamsWorkspaceAuth if successful, None otherwise
        """
        try:
            pk = f"TEAMS#{tenant_id}"
            sk = "AUTH"

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression=(
                    "SET #status = :status, token_expiry = :expiry "
                    "REMOVE revoked_at"
                ),
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": TeamsAuthStatus.ACTIVE.value,
                    ":expiry": token_expiry.isoformat(),
                },
                ReturnValues="ALL_NEW",
            )

            logger.info(
                "Marked Teams tenant as reauthorized",
                extra={"tenant_id": tenant_id},
            )

            return TeamsWorkspaceAuth.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to mark tenant as reauthorized: {e}",
                extra={"tenant_id": tenant_id, "error": str(e)},
            )
            return None

    def update_tokens(
        self, tenant_id: str, token_expiry: datetime
    ) -> TeamsWorkspaceAuth | None:
        """
        Update token expiry after successful token refresh.

        Args:
            tenant_id: Microsoft Entra tenant ID
            token_expiry: New token expiry time

        Returns:
            Updated TeamsWorkspaceAuth if successful, None otherwise
        """
        try:
            pk = f"TEAMS#{tenant_id}"
            sk = "AUTH"

            now = datetime.now(UTC)

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression=(
                    "SET token_expiry = :expiry, "
                    "last_token_refresh = :refresh_time, "
                    "#status = :status"
                ),
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":expiry": token_expiry.isoformat(),
                    ":refresh_time": now.isoformat(),
                    ":status": TeamsAuthStatus.ACTIVE.value,
                },
                ReturnValues="ALL_NEW",
            )

            logger.info(
                "Updated Teams tokens",
                extra={
                    "tenant_id": tenant_id,
                    "token_expiry": token_expiry.isoformat(),
                },
            )

            return TeamsWorkspaceAuth.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to update tokens: {e}",
                extra={"tenant_id": tenant_id, "error": str(e)},
            )
            return None

    def mark_expired(self, tenant_id: str) -> TeamsWorkspaceAuth | None:
        """
        Mark tenant as expired (token refresh failed).

        Args:
            tenant_id: Microsoft Entra tenant ID

        Returns:
            Updated TeamsWorkspaceAuth if successful, None otherwise
        """
        try:
            pk = f"TEAMS#{tenant_id}"
            sk = "AUTH"

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET #status = :status",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": TeamsAuthStatus.EXPIRED.value,
                },
                ReturnValues="ALL_NEW",
            )

            logger.warning(
                "Marked Teams tenant as expired",
                extra={"tenant_id": tenant_id},
            )

            return TeamsWorkspaceAuth.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to mark tenant as expired: {e}",
                extra={"tenant_id": tenant_id, "error": str(e)},
            )
            return None


# Singleton instance for convenience
_teams_repo: TeamsWorkspaceAuthRepository | None = None


def get_teams_repo() -> TeamsWorkspaceAuthRepository:
    """
    Get singleton Teams repository instance.

    Returns:
        TeamsWorkspaceAuthRepository instance
    """
    global _teams_repo
    if _teams_repo is None:
        _teams_repo = TeamsWorkspaceAuthRepository()
    return _teams_repo
