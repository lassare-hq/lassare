"""
Policy Resolver Service

Resolve policies from Portal's Approver Directory.

Reads policy configurations from Portal's DynamoDB table to determine
approvers and escalation behavior for decision requests.

Gateway reads Portal's Approver Directory for policy-based routing.

DynamoDB Schema (Portal table):
- PK: PROJECT#{project_id}
- SK: POLICY#{policy_id}
"""

import logging
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class ResolvedPolicy:
    """Policy data resolved from Portal's Approver Directory."""

    policy_id: str
    project_id: str
    company_id: str
    display_name: str
    approver_ids: list[str]  # References to Approver Directory
    urgency: str  # critical, standard, extended
    escalation_approver_ids: list[str]
    reminder_enabled: bool  # Whether to send reminder notifications
    is_default: bool
    project_name: str | None = None  # Denormalized project name for audit
    environment: str | None = None  # Denormalized environment for audit


class PolicyNotFoundError(Exception):
    """Raised when policy is not found in Portal table."""

    pass


class PolicyResolver:
    """
    Resolves policies from Portal's DynamoDB table.

    Gateway uses this to look up policy configuration when processing
    POST /v1/pause requests with policy_id parameter.
    """

    # DynamoDB key patterns (matching Portal's constants.py)
    PROJECT_PK_PREFIX = "PROJECT#"
    POLICY_SK_PREFIX = "POLICY#"

    def __init__(self, dynamodb_client: Any | None = None) -> None:
        """
        Initialize PolicyResolver.

        Args:
            dynamodb_client: Optional DynamoDB client for testing
        """
        self.settings = get_settings()
        self._dynamodb = dynamodb_client or boto3.client("dynamodb")
        self._table_name = self.settings.portal_table_name

    def resolve_policy(
        self,
        project_id: str,
        policy_id: str,
        company_id: str,
    ) -> ResolvedPolicy:
        """
        Resolve a policy from Portal's Approver Directory.

        Args:
            project_id: Project ID
            policy_id: Policy ID (e.g., "default", "high-value")
            company_id: Company ID for validation

        Returns:
            ResolvedPolicy with approver IDs and escalation config

        Raises:
            PolicyNotFoundError: If policy not found or company mismatch
        """
        try:
            response = self._dynamodb.get_item(
                TableName=self._table_name,
                Key={
                    "PK": {"S": f"{self.PROJECT_PK_PREFIX}{project_id}"},
                    "SK": {"S": f"{self.POLICY_SK_PREFIX}{policy_id}"},
                },
            )

            item = response.get("Item")
            if not item:
                logger.warning(
                    f"Policy not found: {policy_id} in project {project_id}",
                    extra={"project_id": project_id, "policy_id": policy_id},
                )
                raise PolicyNotFoundError(f"Policy not found: {policy_id}")

            # Validate company ownership
            policy_company_id = item.get("companyId", {}).get("S")
            if policy_company_id and policy_company_id != company_id:
                logger.warning(
                    f"Policy company mismatch: expected {company_id}, got {policy_company_id}",
                    extra={
                        "project_id": project_id,
                        "policy_id": policy_id,
                        "expected_company": company_id,
                        "actual_company": policy_company_id,
                    },
                )
                raise PolicyNotFoundError(f"Policy not found: {policy_id}")

            # Check policy status (only active policies)
            status = item.get("status", {}).get("S", "active")
            if status != "active":
                logger.warning(
                    f"Policy is not active: {policy_id} (status: {status})",
                    extra={"project_id": project_id, "policy_id": policy_id, "status": status},
                )
                raise PolicyNotFoundError(f"Policy is not active: {policy_id}")

            # Fetch project info for denormalization
            project_name, environment = self.get_project_info(project_id, company_id)

            return self._parse_policy_item(item, project_name=project_name, environment=environment)

        except ClientError as e:
            logger.error(
                f"DynamoDB error resolving policy {policy_id}: {e}",
                extra={"project_id": project_id, "policy_id": policy_id},
                exc_info=True,
            )
            raise

    def resolve_default_policy(
        self,
        project_id: str,
        company_id: str,
    ) -> ResolvedPolicy | None:
        """
        Resolve the default policy for a project.

        Args:
            project_id: Project ID
            company_id: Company ID for validation

        Returns:
            ResolvedPolicy if default policy exists, None otherwise
        """
        try:
            # Query all policies for the project
            response = self._dynamodb.query(
                TableName=self._table_name,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
                ExpressionAttributeValues={
                    ":pk": {"S": f"{self.PROJECT_PK_PREFIX}{project_id}"},
                    ":sk_prefix": {"S": self.POLICY_SK_PREFIX},
                },
            )

            items = response.get("Items", [])

            # Find the default policy
            for item in items:
                is_default = item.get("isDefault", {}).get("BOOL", False)
                status = item.get("status", {}).get("S", "active")
                policy_company_id = item.get("companyId", {}).get("S")

                if is_default and status == "active" and policy_company_id == company_id:
                    # Fetch project info for denormalization
                    project_name, environment = self.get_project_info(project_id, company_id)
                    return self._parse_policy_item(item, project_name=project_name, environment=environment)

            return None

        except ClientError as e:
            logger.error(
                f"DynamoDB error resolving default policy for project {project_id}: {e}",
                extra={"project_id": project_id},
                exc_info=True,
            )
            raise

    def _parse_policy_item(
        self, item: dict[str, Any], project_name: str | None = None, environment: str | None = None
    ) -> ResolvedPolicy:
        """
        Parse DynamoDB item to ResolvedPolicy.

        Args:
            item: DynamoDB item (with type descriptors)
            project_name: Optional project name to include

        Returns:
            ResolvedPolicy
        """
        # Extract approvers (list of strings)
        approvers = []
        if "approvers" in item and "L" in item["approvers"]:
            approvers = [a["S"] for a in item["approvers"]["L"]]

        # Extract escalation config (now just approvers, timing is percentage-based)
        escalation_approvers = []
        if "escalation" in item and "M" in item["escalation"]:
            esc = item["escalation"]["M"]
            if "approvers" in esc and "L" in esc["approvers"]:
                escalation_approvers = [a["S"] for a in esc["approvers"]["L"]]

        # Extract reminderEnabled (defaults to True for existing policies)
        reminder_enabled = True
        if "reminderEnabled" in item:
            reminder_enabled = item["reminderEnabled"].get("BOOL", True)

        return ResolvedPolicy(
            policy_id=item.get("policyId", {}).get("S", ""),
            project_id=item.get("projectId", {}).get("S", ""),
            company_id=item.get("companyId", {}).get("S", ""),
            display_name=item.get("displayName", {}).get("S", ""),
            approver_ids=approvers,
            urgency=item.get("urgency", {}).get("S", "standard"),
            escalation_approver_ids=escalation_approvers,
            reminder_enabled=reminder_enabled,
            is_default=item.get("isDefault", {}).get("BOOL", False),
            project_name=project_name,
            environment=environment,
        )

    def get_project_info(self, project_id: str, company_id: str) -> tuple[str | None, str | None]:
        """
        Get project name and environment from Portal's table.

        Tries both staging and production environments since we don't know
        which environment the project belongs to.

        Args:
            project_id: Project ID
            company_id: Company ID

        Returns:
            Tuple of (project_name, environment) or (None, None) if not found
        """
        for env in ("staging", "production"):
            try:
                response = self._dynamodb.get_item(
                    TableName=self._table_name,
                    Key={
                        "PK": {"S": f"COMPANY#{company_id}"},
                        "SK": {"S": f"ENV#{env}#PROJECT#{project_id}"},
                    },
                    ProjectionExpression="project_name",
                )

                item = response.get("Item")
                if item and "project_name" in item:
                    return item["project_name"].get("S"), env

            except ClientError as e:
                logger.warning(
                    f"Failed to fetch project info for {project_id} in {env}: {e}",
                    extra={"project_id": project_id, "company_id": company_id, "env": env},
                )

        return None, None


# Singleton instance
_policy_resolver: PolicyResolver | None = None


def get_policy_resolver() -> PolicyResolver:
    """Get singleton PolicyResolver instance."""
    global _policy_resolver
    if _policy_resolver is None:
        _policy_resolver = PolicyResolver()
    return _policy_resolver
