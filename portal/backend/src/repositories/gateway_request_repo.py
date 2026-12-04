"""
Gateway Decision Request Repository

Reads DecisionRequest entities from the Gateway's DynamoDB table (lassare-main-{env}).
This allows the Portal to display approval request history.

Data Model (from Gateway src/repositories/request_repo.py):
- PK: REQ#{request_id}
- SK: METADATA
- GSI1PK: PROJ#{project_id} (for project-based queries)
- GSI1SK: REQ#{timestamp}

Replace sample data with real Gateway DynamoDB queries.
"""

import logging
import os
from datetime import datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class GatewayDecisionRequest(BaseModel):
    """
    Decision request from the Gateway (Feature 001).

    Read-only model for Portal display purposes.
    """

    model_config = ConfigDict(populate_by_name=True)

    request_id: str = Field(..., alias="requestId")
    project_id: str = Field(..., alias="projectId")
    project_name: str | None = Field(default=None, alias="projectName")
    environment: str | None = Field(default=None)
    company_id: str = Field(..., alias="companyId")
    title: str | None = Field(default=None)
    description: str | None = Field(default=None)
    status: str  # pending, approved, rejected, expired
    urgency: str = Field(default="standard")
    created_at: str = Field(..., alias="createdAt")
    expires_at: str = Field(..., alias="expiresAt")
    decided_by: str | None = Field(default=None, alias="decidedBy")
    decided_at: str | None = Field(default=None, alias="decidedAt")
    rejection_comment: str | None = Field(default=None, alias="rejectionComment")
    policy_id: str | None = Field(default=None, alias="policyId")
    context_payload: dict[str, Any] = Field(default_factory=dict, alias="contextPayload")
    notification_channels: list[str] | None = Field(default=None, alias="notificationChannels")
    delivery_blocked: bool = Field(default=False, alias="deliveryBlocked")
    # Feature 004: Ask tool detection (if set, this is an ask request, not approval)
    ask_slack_channel: str | None = Field(default=None, alias="askSlackChannel")


class GatewayRequestRepository:
    """
    Repository for reading DecisionRequest entities from Gateway's table.

    This is a read-only repository - Portal only reads request data.
    """

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """
        Initialize repository with DynamoDB table connection.

        Args:
            table_name: Gateway DynamoDB table name (default: from GATEWAY_TABLE_NAME env var)
            region_name: AWS region (default: us-east-1)
        """
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)

        # Use env var or default based on environment
        if table_name is None:
            table_name = os.environ.get("GATEWAY_TABLE_NAME")
            if not table_name:
                env = os.environ.get("ENVIRONMENT", "dev")
                table_name = f"lassare-main-{env}"

        self.table_name = table_name
        self.table = self.dynamodb.Table(table_name)
        logger.info(f"Initialized GatewayRequestRepository with table {table_name}")

    def _deserialize(self, item: dict[str, Any]) -> GatewayDecisionRequest:
        """
        Convert DynamoDB item to GatewayDecisionRequest model.

        Args:
            item: DynamoDB item

        Returns:
            GatewayDecisionRequest model instance
        """
        import json

        # Parse context_payload if it's a JSON string
        context_payload = item.get("context_payload", {})
        if isinstance(context_payload, str):
            context_payload = json.loads(context_payload)

        return GatewayDecisionRequest(
            request_id=item["request_id"],
            project_id=item["project_id"],
            project_name=item.get("project_name"),
            environment=item.get("environment"),
            company_id=item["company_id"],
            title=item.get("title"),
            description=item.get("description"),
            status=item["status"],
            urgency=item.get("urgency", "standard"),
            created_at=item["created_at"],
            expires_at=item["expires_at"],
            decided_by=item.get("decided_by"),
            decided_at=item.get("decided_at"),
            rejection_comment=item.get("rejection_comment"),
            policy_id=item.get("policy_id"),
            context_payload=context_payload,
            notification_channels=item.get("notification_channels"),
            delivery_blocked=item.get("delivery_blocked", False),
        )

    def get_by_id(self, request_id: str, company_id: str) -> GatewayDecisionRequest | None:
        """
        Get a single decision request by ID.

        Args:
            request_id: Request ID (e.g., req_abc123)
            company_id: Company ID for tenant isolation

        Returns:
            GatewayDecisionRequest or None if not found/not authorized
        """
        try:
            response = self.table.get_item(Key={"PK": f"REQ#{request_id}", "SK": "METADATA"})

            item = response.get("Item")
            if not item:
                return None

            # Multi-tenancy check
            if item.get("company_id") != company_id:
                logger.warning(
                    f"Cross-tenant access denied for request {request_id}",
                    extra={"request_id": request_id, "company_id": company_id},
                )
                return None

            return self._deserialize(item)

        except Exception as e:
            logger.error(f"Failed to get request {request_id}: {e}", exc_info=True)
            raise

    # Fields to fetch for list queries (excludes context_payload for performance)
    # Note: 'status' is a DynamoDB reserved word, so we use #status alias
    LIST_PROJECTION_EXPRESSION = (
        "request_id, project_id, project_name, environment, company_id, "
        "title, description, #status, urgency, created_at, expires_at, "
        "decided_by, decided_at, rejection_comment, policy_id, notification_channels, delivery_blocked"
    )
    LIST_EXPRESSION_ATTRIBUTE_NAMES = {"#status": "status"}

    def query_by_company(
        self,
        company_id: str,
        status: str | None = None,
        project_id: str | None = None,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        limit: int = 100,
        next_token: str | None = None,
        exclude_ask: bool = False,
        environment: str | None = None,
    ) -> tuple[list[GatewayDecisionRequest], str | None]:
        """
        Query decision requests for a company.

        Optimizations:
        - Uses GSI1 (project index) when project_id is provided (faster for project-specific queries)
        - Uses GSI7 (sparse index, approvals only) when exclude_ask=True — no FilterExpression needed
        - Falls back to GSI3 (company index) for company-wide queries (all types)
        - Excludes context_payload from list queries (fetched only in detail view)

        Args:
            company_id: Company ID for tenant isolation
            status: Filter by status (pending, approved, rejected, expired)
            project_id: Filter by project ID
            start_date: Filter requests created after this time
            end_date: Filter requests created before this time
            limit: Maximum number of results
            next_token: Pagination token from previous query
            exclude_ask: If True, exclude ask_ prefixed requests (Feature 004)
            environment: Filter by environment (staging/production)

        Returns:
            Tuple of (list of requests, next_token or None if no more)
        """
        import base64
        import json

        try:
            # OPTIMIZATION: Use GSI1 when project_id is provided (much faster for project-specific queries)
            # GSI1: GSI1PK=PROJ#{project_id}, GSI1SK=REQ#{timestamp}
            if project_id:
                key_condition = Key("GSI1PK").eq(f"PROJ#{project_id}")
                index_name = "GSI1"
                # company_id filter needed for tenant isolation (project_id could theoretically exist in another company)
                filter_conditions = [Attr("company_id").eq(company_id)]
            elif exclude_ask:
                # GSI7: Sparse index — only req_ items should be indexed (at write time)
                # Filter out aprv_ items until legacy GSI7 keys are cleaned up
                gsi_pk_attr = "GSI7PK"
                gsi_sk_attr = "GSI7SK"
                index_name = "GSI7"
                if start_date and end_date:
                    key_condition = Key(gsi_pk_attr).eq(f"COMPANY#{company_id}") & Key(gsi_sk_attr).between(
                        start_date.isoformat(),
                        end_date.isoformat() + "~",
                    )
                elif start_date:
                    key_condition = Key(gsi_pk_attr).eq(f"COMPANY#{company_id}") & Key(gsi_sk_attr).gte(
                        start_date.isoformat()
                    )
                elif end_date:
                    key_condition = Key(gsi_pk_attr).eq(f"COMPANY#{company_id}") & Key(gsi_sk_attr).lte(
                        end_date.isoformat() + "~"
                    )
                else:
                    key_condition = Key(gsi_pk_attr).eq(f"COMPANY#{company_id}")
                filter_conditions = [Attr("request_id").begins_with("req_")]
            else:
                # GSI3: All items (req_ + ask_) for company-level queries
                if start_date and end_date:
                    key_condition = Key("GSI3PK").eq(f"COMPANY#{company_id}") & Key("GSI3SK").between(
                        start_date.isoformat(),
                        end_date.isoformat() + "~",
                    )
                elif start_date:
                    key_condition = Key("GSI3PK").eq(f"COMPANY#{company_id}") & Key("GSI3SK").gte(
                        start_date.isoformat()
                    )
                elif end_date:
                    key_condition = Key("GSI3PK").eq(f"COMPANY#{company_id}") & Key("GSI3SK").lte(
                        end_date.isoformat() + "~"
                    )
                else:
                    key_condition = Key("GSI3PK").eq(f"COMPANY#{company_id}")
                index_name = "GSI3"
                filter_conditions = []

            # Add status filter if provided
            if status:
                filter_conditions.append(Attr("status").eq(status))

            # Filter by environment
            if environment:
                filter_conditions.append(Attr("environment").eq(environment))

            filter_expr = None
            if filter_conditions:
                filter_expr = filter_conditions[0]
                for condition in filter_conditions[1:]:
                    filter_expr = filter_expr & condition

            query_params: dict[str, Any] = {
                "IndexName": index_name,
                "KeyConditionExpression": key_condition,
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
                # OPTIMIZATION: Only fetch fields needed for list view (excludes context_payload)
                "ProjectionExpression": self.LIST_PROJECTION_EXPRESSION,
                "ExpressionAttributeNames": self.LIST_EXPRESSION_ATTRIBUTE_NAMES.copy(),
            }

            # Add filter expression if any
            if filter_expr:
                query_params["FilterExpression"] = filter_expr

            # Add pagination token if provided
            if next_token:
                try:
                    decoded = base64.b64decode(next_token).decode("utf-8")
                    query_params["ExclusiveStartKey"] = json.loads(decoded)
                except Exception:
                    logger.warning(f"Invalid pagination token: {next_token}")

            response = self.table.query(**query_params)
            items = response.get("Items", [])
            requests = [self._deserialize(item) for item in items]

            # Build next token from DynamoDB's LastEvaluatedKey
            result_next_token = None
            last_evaluated_key = response.get("LastEvaluatedKey")
            if last_evaluated_key:
                encoded = base64.b64encode(
                    json.dumps(last_evaluated_key).encode("utf-8")
                ).decode("utf-8")
                result_next_token = encoded

            logger.info(
                f"Retrieved {len(requests)} requests for company {company_id}" +
                (f" project {project_id}" if project_id else "") +
                f" using {index_name}",
                extra={
                    "company_id": company_id,
                    "status": status,
                    "project_id": project_id,
                    "index": index_name,
                    "limit": limit,
                    "has_more": result_next_token is not None,
                },
            )

            return requests, result_next_token

        except Exception as e:
            logger.error(f"Failed to query requests for company {company_id}: {e}", exc_info=True)
            raise

    def query_by_project(
        self,
        project_id: str,
        company_id: str,
        status: str | None = None,
        limit: int = 100,
    ) -> list[GatewayDecisionRequest]:
        """
        Query decision requests for a specific project using GSI1.

        Uses GSI1: GSI1PK=PROJ#{project_id}, GSI1SK=REQ#{timestamp}
        Optimized for list views by excluding context_payload.

        Args:
            project_id: Project ID to query
            company_id: Company ID for tenant isolation
            status: Optional status filter
            limit: Maximum number of results

        Returns:
            List of GatewayDecisionRequest sorted by created_at descending
        """
        try:
            query_params: dict[str, Any] = {
                "IndexName": "GSI1",
                "KeyConditionExpression": Key("GSI1PK").eq(f"PROJ#{project_id}"),
                "FilterExpression": Attr("company_id").eq(company_id),
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
                # OPTIMIZATION: Exclude context_payload for list views
                "ProjectionExpression": self.LIST_PROJECTION_EXPRESSION,
                "ExpressionAttributeNames": self.LIST_EXPRESSION_ATTRIBUTE_NAMES.copy(),
            }

            if status:
                query_params["FilterExpression"] = (
                    Attr("company_id").eq(company_id) & Attr("status").eq(status)
                )

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            requests = [self._deserialize(item) for item in items]

            logger.info(
                f"Retrieved {len(requests)} requests for project {project_id}",
                extra={"project_id": project_id, "company_id": company_id},
            )

            return requests

        except Exception as e:
            logger.error(f"Failed to query requests for project {project_id}: {e}", exc_info=True)
            raise

    def count_pending_by_project(
        self,
        project_id: str,
        company_id: str,
    ) -> int:
        """
        Count pending (active) requests for a project.

        Uses GSI1 with Select=COUNT for maximum efficiency - no data transfer.

        Args:
            project_id: Project ID to count
            company_id: Company ID for tenant isolation

        Returns:
            Number of pending requests
        """
        try:
            # Use Select=COUNT for zero data transfer
            query_params = {
                "IndexName": "GSI1",
                "KeyConditionExpression": Key("GSI1PK").eq(f"PROJ#{project_id}"),
                "FilterExpression": Attr("company_id").eq(company_id) & Attr("status").eq("pending"),
                "Select": "COUNT",
            }

            pending_count = 0
            last_evaluated_key = None

            while True:
                if last_evaluated_key:
                    query_params["ExclusiveStartKey"] = last_evaluated_key

                response = self.table.query(**query_params)
                pending_count += response.get("Count", 0)

                last_evaluated_key = response.get("LastEvaluatedKey")
                if not last_evaluated_key:
                    break

            logger.debug(
                f"Counted pending requests for project {project_id}: {pending_count}",
                extra={"project_id": project_id, "company_id": company_id},
            )

            return pending_count

        except Exception as e:
            logger.error(f"Failed to count pending requests for project {project_id}: {e}", exc_info=True)
            return 0

    def query_delivery_history(
        self,
        request_id: str,
        company_id: str,
        limit: int = 100,
    ) -> list[dict]:
        """
        Query delivery history for a request.

        Reads delivery records from Gateway DynamoDB:
        PK=REQ#{request_id}, SK begins_with DELIVERY#

        Args:
            request_id: Request ID to query deliveries for
            company_id: Company ID for tenant isolation
            limit: Maximum number of records to return

        Returns:
            List of delivery record dicts sorted by timestamp descending
        """
        try:
            # First verify the request belongs to this company
            request = self.get_by_id(request_id, company_id)
            if not request:
                logger.warning(
                    f"Request {request_id} not found or not authorized for company {company_id}"
                )
                return []

            # Query delivery records: PK=REQ#{request_id}, SK begins_with DELIVERY#
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}")
                & Key("SK").begins_with("DELIVERY#"),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )

            items = response.get("Items", [])

            # Convert to delivery record format
            deliveries = []
            for item in items:
                deliveries.append({
                    "timestamp": item.get("timestamp"),
                    "channel": item.get("channel"),
                    "recipient": item.get("recipient"),
                    "status": item.get("status"),
                    "errorCode": item.get("error_code"),
                    "errorMessage": item.get("error_message"),
                    "statusCode": item.get("status_code"),
                    "latencyMs": item.get("latency_ms"),
                    "attempt": item.get("attempt", 1),
                    "messageId": item.get("message_id"),
                })

            logger.info(
                f"Retrieved {len(deliveries)} delivery records for request {request_id}",
                extra={"request_id": request_id, "company_id": company_id},
            )

            return deliveries

        except Exception as e:
            logger.error(f"Failed to query delivery history for request {request_id}: {e}", exc_info=True)
            return []

    def update_request(
        self,
        request_id: str,
        company_id: str,
        updates: dict[str, Any],
    ) -> bool:
        """
        Update a decision request.

        Updates specific attributes on a Gateway decision request.
        Used for admin actions (retry, cancel).

        Args:
            request_id: Request ID to update
            company_id: Company ID for tenant isolation
            updates: Dict of attribute names to new values

        Returns:
            True if update succeeded, False otherwise
        """
        try:
            # First verify the request belongs to this company
            request = self.get_by_id(request_id, company_id)
            if not request:
                logger.warning(
                    f"Request {request_id} not found or not authorized for company {company_id}"
                )
                return False

            # Build update expression
            update_parts = []
            expression_values = {}
            expression_names = {}

            for i, (key, value) in enumerate(updates.items()):
                attr_name = f"#attr{i}"
                attr_value = f":val{i}"
                update_parts.append(f"{attr_name} = {attr_value}")
                expression_names[attr_name] = key
                expression_values[attr_value] = value

            update_expression = "SET " + ", ".join(update_parts)

            self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression=update_expression,
                ExpressionAttributeNames=expression_names,
                ExpressionAttributeValues=expression_values,
            )

            logger.info(
                f"Updated request {request_id}",
                extra={"request_id": request_id, "updates": list(updates.keys())},
            )

            return True

        except Exception as e:
            logger.error(f"Failed to update request {request_id}: {e}", exc_info=True)
            return False

    def query_approvers(
        self,
        request_id: str,
        company_id: str,
    ) -> list[dict]:
        """
        Query HumanApprover records for a request (Phase 51 - delivery status).

        Reads approver records from Gateway DynamoDB:
        PK=REQ#{request_id}, SK begins_with APPROVER#

        Args:
            request_id: Request ID to query approvers for
            company_id: Company ID for tenant isolation

        Returns:
            List of approver dicts with delivery_status
        """
        try:
            # First verify the request belongs to this company
            request = self.get_by_id(request_id, company_id)
            if not request:
                logger.warning(
                    f"Request {request_id} not found or not authorized for company {company_id}"
                )
                return []

            # Query approver records: PK=REQ#{request_id}, SK begins_with APPROVER#
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}")
                & Key("SK").begins_with("APPROVER#"),
                ScanIndexForward=True,
            )

            items = response.get("Items", [])

            # Convert to approver format
            approvers = []
            for item in items:
                approvers.append({
                    "userId": item.get("user_id"),
                    "status": item.get("status"),
                    "decisionMadeAt": item.get("decision_made_at"),
                    "isPrimary": item.get("is_primary", False),
                    "approverId": item.get("approver_id"),
                    "deliveryStatus": item.get("delivery_status", "pending"),
                    "deliveryError": item.get("delivery_error"),
                })

            logger.info(
                f"Retrieved {len(approvers)} approvers for request {request_id}",
                extra={"request_id": request_id, "company_id": company_id},
            )

            return approvers

        except Exception as e:
            logger.error(f"Failed to query approvers for request {request_id}: {e}", exc_info=True)
            return []
