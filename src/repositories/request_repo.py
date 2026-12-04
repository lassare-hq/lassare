"""
Decision Request Repository

Data access layer for DecisionRequest and HumanApprover entities in DynamoDB.

- DecisionRequest repository (create, get, update, query by project)
- HumanApprover repository methods (link approvers to requests)
- Multi-tenancy: All queries filtered by company_id

Data Model:
DecisionRequest:
- PK: REQ#{request_id}
- SK: METADATA
- GSI1PK: PROJ#{project_id}
- GSI1SK: REQ#{timestamp}
- GSI2PK: STATUS#{status}
- GSI2SK: EXPIRES#{expires_at}

HumanApprover:
- PK: REQ#{request_id}
- SK: APPROVER#{user_id}
- GSI1PK: USER#{user_id}
- GSI1SK: REQ#{request_id}
"""

from typing import Any

from boto3.dynamodb.conditions import Attr, Key

from src.models.decision_request import DecisionRequest
from src.models.human_approver import HumanApprover
from src.repositories.dynamodb_base import DynamoDBBaseRepository
from src.repositories.dynamodb_schema import EntityType
from src.utils.exceptions import ConflictError, DecisionAlreadyMadeError, ForbiddenError, NotFoundError, RepositoryError


class DecisionRequestRepository(DynamoDBBaseRepository[DecisionRequest]):
    """Repository for managing DecisionRequest entities in DynamoDB."""

    @property
    def entity_type(self) -> EntityType:
        """Entity type for DecisionRequest."""
        return EntityType.DECISION_REQUEST

    def _serialize(self, model: DecisionRequest) -> dict[str, Any]:
        """Convert DecisionRequest model to DynamoDB item."""
        return model.to_dynamodb_item()

    def _deserialize(self, item: dict[str, Any]) -> DecisionRequest:
        """Convert DynamoDB item to DecisionRequest model."""
        return DecisionRequest.from_dynamodb_item(item)

    def create(self, request: DecisionRequest) -> DecisionRequest:
        """
        Create a new decision request.

        Args:
            request: DecisionRequest to persist

        Returns:
            Created DecisionRequest

        Raises:
            ConflictError: If request_id already exists
            RepositoryError: If create fails
        """
        try:
            item = {
                "PK": f"REQ#{request.request_id}",
                "SK": "METADATA",
                "EntityType": "DecisionRequest",
                # GSI1: Project-based queries
                "GSI1PK": f"PROJ#{request.project_id}",
                "GSI1SK": f"REQ#{request.created_at}",
                # GSI2: Timeout monitoring
                "GSI2PK": f"STATUS#{request.status}",
                "GSI2SK": f"EXPIRES#{request.expires_at}",
                # GSI3: Company-level queries (Portal requests list — all types)
                "GSI3PK": f"COMPANY#{request.company_id}",
                "GSI3SK": request.created_at,
                # GSI7: Approval-only queries (Portal Requests page — excludes ask)
                # Only populated for req_ items; ask_ items not indexed on GSI7
                **({"GSI7PK": f"COMPANY#{request.company_id}",
                    "GSI7SK": request.created_at}
                   if request.request_id.startswith("req_") else {}),
                # Core fields
                "request_id": request.request_id,
                "project_id": request.project_id,
                "company_id": request.company_id,
                "context_payload": request.context_payload,
                "status": request.status,
                "urgency": request.urgency,
                "created_at": request.created_at,
                "expires_at": request.expires_at,
                "escalate_at": request.escalate_at,
            }

            # Optional fields
            if request.reminder_at:
                item["reminder_at"] = request.reminder_at
            if request.title:
                item["title"] = request.title
            if request.description:
                item["description"] = request.description
            if request.decided_by:
                item["decided_by"] = request.decided_by
            if request.decided_at:
                item["decided_at"] = request.decided_at
            if request.rejection_comment:
                item["rejection_comment"] = request.rejection_comment
            if request.pii_fields:
                item["pii_fields"] = request.pii_fields
            if request.fallback_approver:
                item["fallback_approver"] = request.fallback_approver
            if request.callback_url:
                item["callback_url"] = request.callback_url
            if request.callback_secret:
                item["callback_secret"] = request.callback_secret
            if request.callback_events:
                item["callback_events"] = request.callback_events
            if request.notification_channels:
                item["notification_channels"] = request.notification_channels
            if request.policy_id:
                item["policy_id"] = request.policy_id
            if request.project_name:
                item["project_name"] = request.project_name
            if request.environment:
                item["environment"] = request.environment
            # Timeout tracking fields
            if request.reminder_sent:
                item["reminder_sent"] = request.reminder_sent
            if request.escalation_sent:
                item["escalation_sent"] = request.escalation_sent
            if request.escalated_at:
                item["escalated_at"] = request.escalated_at

            # WebSocket connection
            if request.connection_id:
                item["connection_id"] = request.connection_id
                # GSI5: For connection-based queries (find requests by connection)
                item["GSI5PK"] = f"CONN#{request.connection_id}"
                item["GSI5SK"] = f"REQ#{request.request_id}"

            # Conditional write: fail if request_id already exists
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
            return request

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ConflictError(f"DecisionRequest {request.request_id} already exists") from None
        except Exception as e:
            raise RepositoryError(f"Failed to create decision request: {e}") from e

    def get(self, request_id: str, company_id: str) -> DecisionRequest:
        """
        Get decision request by ID (multi-tenancy filtered).

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation

        Returns:
            DecisionRequest object

        Raises:
            NotFoundError: If request not found
            ForbiddenError: If cross-tenant access attempted
        """
        try:
            response = self.table.get_item(Key={"PK": f"REQ#{request_id}", "SK": "METADATA"})

            item = response.get("Item")
            if not item:
                raise NotFoundError(f"DecisionRequest {request_id} not found")

            # Multi-tenancy: Verify company_id matches
            if item.get("company_id") != company_id:
                raise ForbiddenError("Cross-tenant access denied")

            return self._item_to_decision_request(item)

        except (NotFoundError, ForbiddenError):
            raise
        except Exception as e:
            raise RepositoryError(f"Failed to get decision request {request_id}: {e}") from e

    def update(self, request_id: str, company_id: str, updates: dict[str, Any]) -> DecisionRequest:
        """
        Update decision request fields (multi-tenancy enforced).

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation
            updates: Fields to update (status, decided_by, decided_at, etc.)

        Returns:
            Updated DecisionRequest

        Raises:
            NotFoundError: If request not found
            ForbiddenError: If cross-tenant access attempted
        """
        try:
            # Build update expression
            update_expr_parts = []
            expr_attr_names = {}
            expr_attr_values = {}

            for i, (key, value) in enumerate(updates.items()):
                placeholder_name = f"#attr{i}"
                placeholder_value = f":val{i}"
                update_expr_parts.append(f"{placeholder_name} = {placeholder_value}")
                expr_attr_names[placeholder_name] = key
                expr_attr_values[placeholder_value] = value

            # Update GSI2 if status is being updated
            if "status" in updates:
                update_expr_parts.append("#gsi2pk = :gsi2pk")
                expr_attr_names["#gsi2pk"] = "GSI2PK"
                expr_attr_values[":gsi2pk"] = f"STATUS#{updates['status']}"

            update_expr = "SET " + ", ".join(update_expr_parts)

            # Add company_id to expression values for condition check
            expr_attr_values_with_company = {**expr_attr_values, ":company_id": company_id}

            # Conditional update: verify company_id matches (multi-tenancy)
            response = self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_attr_names,
                ExpressionAttributeValues=expr_attr_values_with_company,
                ConditionExpression="company_id = :company_id",
                ReturnValues="ALL_NEW",
            )

            return self._item_to_decision_request(response["Attributes"])

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            # Could be not found OR cross-tenant access
            raise ForbiddenError("Request not found or cross-tenant access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to update decision request {request_id}: {e}") from e

    def update_status_atomic(
        self,
        request_id: str,
        company_id: str,
        new_status: str,
        decided_by: str,
        decided_at: str,
        rejection_comment: str | None = None,
    ) -> DecisionRequest:
        """
        Atomically update request status (first-response-wins).

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation
            new_status: New status (approved/rejected)
            decided_by: User who made the decision
            decided_at: ISO 8601 timestamp
            rejection_comment: Optional rejection comment (for rejected requests)

        Returns:
            Updated DecisionRequest

        Raises:
            ConflictError: If status is not "pending" (already decided)
            ForbiddenError: If cross-tenant access attempted
        """
        try:
            # Build UpdateExpression dynamically based on whether comment is provided
            update_expr = (
                "SET #status = :new_status, #decided_by = :decided_by, #decided_at = :decided_at, #gsi2pk = :gsi2pk"
            )
            expr_attr_names = {
                "#status": "status",
                "#decided_by": "decided_by",
                "#decided_at": "decided_at",
                "#gsi2pk": "GSI2PK",
            }
            expr_attr_values = {
                ":new_status": new_status,
                ":decided_by": decided_by,
                ":decided_at": decided_at,
                ":gsi2pk": f"STATUS#{new_status}",
                ":pending": "pending",
                ":company_id": company_id,
            }

            # Add rejection_comment if provided
            if rejection_comment:
                update_expr += ", #rejection_comment = :rejection_comment"
                expr_attr_names["#rejection_comment"] = "rejection_comment"
                expr_attr_values[":rejection_comment"] = rejection_comment

            response = self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_attr_names,
                ExpressionAttributeValues=expr_attr_values,
                # Atomic locking: status must be pending AND company_id must match
                ConditionExpression="#status = :pending AND company_id = :company_id",
                ReturnValues="ALL_NEW",
            )

            return self._item_to_decision_request(response["Attributes"])

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            # Check if request exists to provide better error message
            try:
                existing = self.get(request_id, company_id)
                if existing.status != "pending":
                    # Use DecisionAlreadyMadeError for better Slack UI handling
                    raise DecisionAlreadyMadeError(
                        f"Request already {existing.status} by {existing.decided_by}"
                    )
                else:
                    raise ForbiddenError("Cross-tenant access denied")
            except NotFoundError:
                raise ForbiddenError("Request not found or cross-tenant access denied") from None
        except (DecisionAlreadyMadeError, ConflictError, ForbiddenError):
            raise
        except Exception as e:
            raise RepositoryError(f"Failed to update request status atomically: {e}") from e

    def query_by_project(
        self, project_id: str, company_id: str, limit: int = 100, cursor: str | None = None
    ) -> dict[str, Any]:
        """
        Query decision requests by project (multi-tenancy filtered).

        Args:
            project_id: Project ID
            company_id: Company ID for tenant isolation
            limit: Maximum number of results
            cursor: Pagination cursor

        Returns:
            Dict with:
                - items: List[DecisionRequest]
                - next_cursor: Optional pagination cursor
        """
        try:
            query_params = {
                "IndexName": "GSI1",
                "KeyConditionExpression": Key("GSI1PK").eq(f"PROJ#{project_id}"),
                "FilterExpression": Attr("company_id").eq(company_id),
                "Limit": limit,
                "ScanIndexForward": False,  # Sort by created_at descending
            }

            if cursor:
                query_params["ExclusiveStartKey"] = cursor

            response = self.table.query(**query_params)

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            result = {"items": requests}
            if "LastEvaluatedKey" in response:
                result["next_cursor"] = response["LastEvaluatedKey"]

            return result

        except Exception as e:
            raise RepositoryError(f"Failed to query requests by project {project_id}: {e}") from e

    def query_pending_expired(self, current_time: str) -> list[DecisionRequest]:
        """
        Query pending requests that have expired (for timeout monitoring).

        Args:
            current_time: ISO 8601 timestamp to compare against expires_at

        Returns:
            List of expired DecisionRequest objects
        """
        try:
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=Key("GSI2PK").eq("STATUS#pending") & Key("GSI2SK").lt(f"EXPIRES#{current_time}"),
            )

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            return requests

        except Exception as e:
            raise RepositoryError(f"Failed to query pending expired requests: {e}") from e

    def query_pending_requests(self, limit: int = 100) -> list[DecisionRequest]:
        """
        Query all pending requests (for timeout monitoring).

        Uses GSI2 to efficiently find pending requests.
        Returns requests sorted by expires_at (ascending) for priority processing.

        Args:
            limit: Maximum number of requests to return

        Returns:
            List of pending DecisionRequest objects
        """
        try:
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=Key("GSI2PK").eq("STATUS#pending"),
                Limit=limit,
                ScanIndexForward=True,  # Sort by expires_at ascending (soonest expiry first)
            )

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            return requests

        except Exception as e:
            raise RepositoryError(f"Failed to query pending requests: {e}") from e

    def query_pending_needing_action(self, current_time: str, limit: int = 100) -> list[DecisionRequest]:
        """
        Query pending requests that need action NOW.

        Filters at database level to only return requests where:
        - expires_at <= current_time (need to expire), OR
        - escalate_at <= current_time (need to escalate), OR
        - reminder_at <= current_time (need to remind)

        Uses GSI2SK filter to efficiently find only requests needing action.

        Args:
            current_time: ISO 8601 timestamp to compare against
            limit: Maximum number of requests to return

        Returns:
            List of pending DecisionRequest objects needing action
        """
        try:
            # Query pending requests with expires_at <= current_time
            # This gets requests that have passed their expiry time
            # We then filter in Python for reminder_at and escalate_at since
            # DynamoDB can only filter on the sort key (expires_at in GSI2SK)
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=(
                    Key("GSI2PK").eq("STATUS#pending") &
                    Key("GSI2SK").lte(f"EXPIRES#{current_time}")
                ),
                Limit=limit,
                ScanIndexForward=True,  # Sort by expires_at ascending
            )

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            return requests

        except Exception as e:
            raise RepositoryError(f"Failed to query pending requests needing action: {e}") from e

    def query_pending_for_reminder(self, current_time: str, limit: int = 100) -> list[DecisionRequest]:
        """
        Query pending requests needing reminder.

        Since reminder_at is not in GSI2SK, we query all pending and filter.
        For large scale, consider adding a GSI3 with reminder_at as sort key.

        Args:
            current_time: ISO 8601 timestamp
            limit: Maximum number of requests

        Returns:
            List of pending requests where reminder_at <= current_time and reminder_sent=False
        """
        try:
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=Key("GSI2PK").eq("STATUS#pending"),
                FilterExpression=(
                    Attr("reminder_at").lte(current_time) &
                    Attr("reminder_sent").ne(True)
                ),
                Limit=limit,
                ScanIndexForward=True,
            )

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            return requests

        except Exception as e:
            raise RepositoryError(f"Failed to query pending requests for reminder: {e}") from e

    def query_pending_for_escalation(self, current_time: str, limit: int = 100) -> list[DecisionRequest]:
        """
        Query pending requests needing escalation.

        Since escalate_at is not in GSI2SK, we query all pending and filter.
        For large scale, consider adding a GSI3 with escalate_at as sort key.

        Args:
            current_time: ISO 8601 timestamp
            limit: Maximum number of requests

        Returns:
            List of pending requests where escalate_at <= current_time and escalation_sent=False
        """
        try:
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=Key("GSI2PK").eq("STATUS#pending"),
                FilterExpression=(
                    Attr("escalate_at").lte(current_time) &
                    Attr("escalation_sent").ne(True)
                ),
                Limit=limit,
                ScanIndexForward=True,
            )

            requests = []
            for item in response.get("Items", []):
                requests.append(self._item_to_decision_request(item))

            return requests

        except Exception as e:
            raise RepositoryError(f"Failed to query pending requests for escalation: {e}") from e

    def mark_reminder_sent(self, request_id: str, company_id: str) -> None:
        """
        Mark reminder as sent for a request.

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation

        Raises:
            ForbiddenError: If cross-tenant access attempted
            RepositoryError: If update fails
        """
        try:
            self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression="SET #reminder_sent = :true",
                ExpressionAttributeNames={"#reminder_sent": "reminder_sent"},
                ExpressionAttributeValues={":true": True, ":company_id": company_id},
                ConditionExpression="company_id = :company_id",
            )
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ForbiddenError("Request not found or cross-tenant access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to mark reminder sent for request {request_id}: {e}") from e

    def mark_escalation_sent(self, request_id: str, company_id: str, escalated_at: str) -> None:
        """
        Mark escalation as sent for a request.

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation
            escalated_at: ISO 8601 timestamp when escalation was triggered

        Raises:
            ForbiddenError: If cross-tenant access attempted
            RepositoryError: If update fails
        """
        try:
            self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression="SET #escalation_sent = :true, #escalated_at = :escalated_at",
                ExpressionAttributeNames={
                    "#escalation_sent": "escalation_sent",
                    "#escalated_at": "escalated_at",
                },
                ExpressionAttributeValues={
                    ":true": True,
                    ":escalated_at": escalated_at,
                    ":company_id": company_id,
                },
                ConditionExpression="company_id = :company_id",
            )
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ForbiddenError("Request not found or cross-tenant access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to mark escalation sent for request {request_id}: {e}") from e

    def update_status(self, request_id: str, status: str, company_id: str) -> None:
        """
        Update request status (for timeout expiry).

        Args:
            request_id: Decision request ID
            status: New status (e.g., "expired")
            company_id: Company ID for tenant isolation

        Raises:
            ForbiddenError: If cross-tenant access attempted
            RepositoryError: If update fails
        """
        try:
            self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                UpdateExpression="SET #status = :status, #gsi2pk = :gsi2pk",
                ExpressionAttributeNames={
                    "#status": "status",
                    "#gsi2pk": "GSI2PK",
                },
                ExpressionAttributeValues={
                    ":status": status,
                    ":gsi2pk": f"STATUS#{status}",
                    ":company_id": company_id,
                },
                ConditionExpression="company_id = :company_id",
            )
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ForbiddenError("Request not found or cross-tenant access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to update status for request {request_id}: {e}") from e

    def _item_to_decision_request(self, item: dict[str, Any]) -> DecisionRequest:
        """Convert DynamoDB item to DecisionRequest model."""
        import json

        # Parse context_payload if it's a JSON string (may be stripped after delivery)
        context_payload = item.get("context_payload", {})
        if isinstance(context_payload, str):
            context_payload = json.loads(context_payload)

        return DecisionRequest(
            request_id=item["request_id"],
            project_id=item["project_id"],
            project_name=item.get("project_name"),
            environment=item.get("environment"),
            company_id=item["company_id"],
            title=item.get("title"),
            description=item.get("description"),
            context_payload=context_payload,
            status=item["status"],
            urgency=item.get("urgency", "standard"),
            created_at=item["created_at"],
            expires_at=item["expires_at"],
            reminder_at=item.get("reminder_at"),
            escalate_at=item["escalate_at"],
            decided_by=item.get("decided_by"),
            decided_at=item.get("decided_at"),
            rejection_comment=item.get("rejection_comment"),
            pii_fields=item.get("pii_fields"),
            fallback_approver=item.get("fallback_approver"),
            callback_url=item.get("callback_url"),
            callback_secret=item.get("callback_secret"),
            callback_events=item.get("callback_events", ["decided", "expired"]),
            # WebSocket connection
            connection_id=item.get("connection_id"),
            notification_channels=item.get("notification_channels"),
            policy_id=item.get("policy_id"),
            # Timeout tracking fields
            reminder_sent=item.get("reminder_sent", False),
            escalation_sent=item.get("escalation_sent", False),
            escalated_at=item.get("escalated_at"),
            # Feature 004: Ask tool Slack fields (for timeout message updates)
            ask_slack_channel=item.get("askSlackChannel"),
            ask_slack_ts=item.get("askSlackTs"),
            ask_slack_user_id=item.get("askSlackUserId"),
            ask_slack_token_encrypted=item.get("askSlackTokenEncrypted"),
        )


class HumanApproverRepository(DynamoDBBaseRepository):
    """Repository for managing HumanApprover entities in DynamoDB."""

    @property
    def entity_type(self) -> EntityType:
        return EntityType.HUMAN_APPROVER

    def _serialize(self, model: HumanApprover) -> dict[str, Any]:
        """Convert HumanApprover model to DynamoDB item."""
        item = {
            "PK": f"REQ#{model.request_id}",
            "SK": f"APPROVER#{model.user_id}",
            "EntityType": "HumanApprover",
            "GSI1PK": f"USER#{model.user_id}",
            "GSI1SK": f"REQ#{model.request_id}",
            "user_id": model.user_id,
            "request_id": model.request_id,
            "status": model.status,
            "decision_made_at": model.decision_made_at,
        }
        # Include optional priority fields if set
        if model.is_primary:
            item["is_primary"] = model.is_primary
        if model.approver_id:
            item["approver_id"] = model.approver_id
        # Include delivery status fields
        if model.delivery_status:
            item["delivery_status"] = model.delivery_status
        if model.delivery_error:
            item["delivery_error"] = model.delivery_error
        return item

    def _deserialize(self, item: dict[str, Any]) -> HumanApprover:
        """Convert DynamoDB item to HumanApprover model."""
        return HumanApprover(
            userId=item["user_id"],
            requestId=item["request_id"],
            status=item["status"],
            decisionMadeAt=item["decision_made_at"],
            # Load optional priority fields
            isPrimary=item.get("is_primary", False),
            approverId=item.get("approver_id"),
            # Load delivery status fields
            deliveryStatus=item.get("delivery_status", "pending"),
            deliveryError=item.get("delivery_error"),
        )

    def create(self, approver: HumanApprover) -> HumanApprover:
        """
        Link a human approver to a decision request.

        Args:
            approver: HumanApprover to persist

        Returns:
            Created HumanApprover
        """
        try:
            item = {
                "PK": f"REQ#{approver.request_id}",
                "SK": f"APPROVER#{approver.user_id}",
                "EntityType": "HumanApprover",
                # GSI1: User-based queries
                "GSI1PK": f"USER#{approver.user_id}",
                "GSI1SK": f"REQ#{approver.request_id}",
                # Fields
                "user_id": approver.user_id,
                "request_id": approver.request_id,
                "status": approver.status,
                "decision_made_at": approver.decision_made_at,
            }

            # Include optional priority fields if set
            if approver.is_primary:
                item["is_primary"] = approver.is_primary
            if approver.approver_id:
                item["approver_id"] = approver.approver_id
            # Include delivery status fields
            if approver.delivery_status:
                item["delivery_status"] = approver.delivery_status
            if approver.delivery_error:
                item["delivery_error"] = approver.delivery_error

            self.table.put_item(Item=item)
            return approver

        except Exception as e:
            raise RepositoryError(f"Failed to create human approver: {e}") from e

    def update_delivery_status(
        self,
        request_id: str,
        user_id: str,
        delivery_status: str,
        delivery_error: str | None = None,
    ) -> None:
        """
        Update delivery status for an approver.

        Called by notification_worker after delivery success or failure.

        Args:
            request_id: Decision request ID
            user_id: Approver user ID (email, slack_user:U..., webhook:whk_...)
            delivery_status: "delivered" or "failed"
            delivery_error: Error message if failed
        """
        try:
            update_expr = "SET delivery_status = :status"
            expr_values: dict[str, Any] = {":status": delivery_status}

            if delivery_error:
                update_expr += ", delivery_error = :error"
                expr_values[":error"] = delivery_error

            self.table.update_item(
                Key={
                    "PK": f"REQ#{request_id}",
                    "SK": f"APPROVER#{user_id}",
                },
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_values,
            )

        except Exception as e:
            raise RepositoryError(f"Failed to update delivery status: {e}") from e

    def get_by_request(self, request_id: str) -> list[HumanApprover]:
        """
        Get all approvers for a request.

        Args:
            request_id: Decision request ID

        Returns:
            List of HumanApprover objects
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}") & Key("SK").begins_with("APPROVER#")
            )

            approvers = []
            for item in response.get("Items", []):
                approvers.append(self._item_to_human_approver(item))

            return approvers

        except Exception as e:
            raise RepositoryError(f"Failed to get approvers for request {request_id}: {e}") from e

    def get_by_user(self, user_id: str, limit: int = 100) -> list[HumanApprover]:
        """
        Get all approver records for a user.

        Args:
            user_id: User ID
            limit: Maximum number of results

        Returns:
            List of HumanApprover objects
        """
        try:
            response = self.table.query(
                IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"USER#{user_id}"), Limit=limit
            )

            approvers = []
            for item in response.get("Items", []):
                approvers.append(self._item_to_human_approver(item))

            return approvers

        except Exception as e:
            raise RepositoryError(f"Failed to get approver records for user {user_id}: {e}") from e

    def update_status(self, request_id: str, user_id: str, status: str, decision_made_at: str) -> HumanApprover:
        """
        Update approver status after decision.

        Args:
            request_id: Decision request ID
            user_id: User ID
            status: New status (approved/rejected)
            decision_made_at: ISO 8601 timestamp

        Returns:
            Updated HumanApprover
        """
        try:
            response = self.table.update_item(
                Key={"PK": f"REQ#{request_id}", "SK": f"APPROVER#{user_id}"},
                UpdateExpression="SET #status = :status, #decision_made_at = :decision_made_at",
                ExpressionAttributeNames={"#status": "status", "#decision_made_at": "decision_made_at"},
                ExpressionAttributeValues={":status": status, ":decision_made_at": decision_made_at},
                ReturnValues="ALL_NEW",
            )

            return self._item_to_human_approver(response["Attributes"])

        except Exception as e:
            raise RepositoryError(f"Failed to update approver status: {e}") from e

    def _item_to_human_approver(self, item: dict[str, Any]) -> HumanApprover:
        """Convert DynamoDB item to HumanApprover model."""
        return HumanApprover(
            user_id=item["user_id"],
            request_id=item["request_id"],
            status=item["status"],
            decision_made_at=item["decision_made_at"],
            # Load optional priority fields
            is_primary=item.get("is_primary", False),
            approver_id=item.get("approver_id"),
            # Load delivery status fields
            delivery_status=item.get("delivery_status", "pending"),
            delivery_error=item.get("delivery_error"),
        )
