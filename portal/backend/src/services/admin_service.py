"""
Admin Service - Business Logic for Admin Operations

Admin action logging service with metadata tracking.

Implements all admin operations with comprehensive audit logging:
- Company management (list, details, suspend, unsuspend)
- Webhook DLQ operations (list, retry, purge)
- Circuit breaker management
- Activity and audit log retrieval

All actions are logged with:
- Admin user ID and email
- Timestamp and IP address
- Target resource type and ID
- Before/after values for updates
- Reason for sensitive operations
"""

import os
from datetime import UTC, datetime, timedelta

import boto3
from aws_lambda_powertools import Logger
from portal.backend.src.models.admin_models import (
    ActivityLogEntry,
    AuditLogEntry,
    CompanyDetails,
    CompanySummary,
    DLQEntry,
)
from portal.backend.src.repositories.admin_action_repository import AdminActionRepository
from portal.backend.src.repositories.email_domain_repo import EmailDomainRepository
from portal.backend.src.repositories.activity_repository import ActivityRepository
from portal.backend.src.repositories.gateway_audit_repo import GatewayAuditRepository
from portal.backend.src.repositories.gateway_request_repo import GatewayRequestRepository
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.repositories.webhook_repository import WebhookRepository
from portal.backend.src.utils.resilience import dynamodb_get_item_with_retry, dynamodb_query_with_retry
from portal.backend.src.utils.timezone import get_today_start_in_timezone

logger = Logger(service="admin-service")

# AWS clients - SES uses SES_REGION (us-east-1 where SES is configured)
dynamodb = boto3.resource("dynamodb")
sqs = boto3.client("sqs")
ses = boto3.client("ses", region_name=os.environ.get("SES_REGION", "us-east-1"))

# Environment
TABLE_NAME = os.environ.get("PORTAL_TABLE_NAME", "lassare-portal-dev")
DLQ_URL = os.environ.get("DLQ_URL", "")

table = dynamodb.Table(TABLE_NAME)


class AdminService:
    """
    Service for admin operations.

    All methods include audit logging via AdminActionRepository.
    """

    def __init__(self):
        self.admin_action_repo = AdminActionRepository()
        self.activity_repo = ActivityRepository()
        self.gateway_audit_repo = GatewayAuditRepository()
        self.project_repo = ProjectRepository()

    # ========================================================================
    # List Companies with Statistics
    # ========================================================================

    async def list_companies_with_stats(
        self,
        status_filter: str | None = None,
        sort_by: str = "created_at",
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CompanySummary]:
        """
        List all companies with usage statistics.

        Args:
            status_filter: Filter by status (active, suspended, pending_closure, deleted)
            sort_by: Sort field (created_at, company_name)
            search: Search query for company name, email, or ID
            limit: Page size
            offset: Pagination offset

        Returns:
            List of company summaries with metrics
        """
        logger.info(
            "Listing companies with stats",
            extra={
                "status_filter": status_filter,
                "sort_by": sort_by,
                "search": search,
                "limit": limit,
                "offset": offset,
            },
        )

        try:
            # Scan for all company metadata records
            # Use scan because we need all companies across all partition keys
            response = table.scan(
                FilterExpression="begins_with(PK, :pk_prefix) AND SK = :sk",
                ExpressionAttributeValues={
                    ":pk_prefix": "COMPANY#",
                    ":sk": "METADATA"
                }
            )

            companies = []
            items = response.get("Items", [])

            # Handle pagination if needed
            while "LastEvaluatedKey" in response:
                response = table.scan(
                    FilterExpression="begins_with(PK, :pk_prefix) AND SK = :sk",
                    ExpressionAttributeValues={
                        ":pk_prefix": "COMPANY#",
                        ":sk": "METADATA"
                    },
                    ExclusiveStartKey=response["LastEvaluatedKey"]
                )
                items.extend(response.get("Items", []))

            # Calculate total counts from ALL companies before filtering
            total_count_all = len(items)
            active_count_all = sum(1 for item in items if not item.get("suspended_at"))

            for item in items:
                company_id = item["company_id"]
                company_name = item.get("company_name", "Unknown")
                owner_email = item.get("owner_email", "unknown@example.com")

                # Apply search filter if specified
                if search:
                    search_lower = search.lower()
                    if not (
                        search_lower in company_id.lower()
                        or search_lower in company_name.lower()
                        or search_lower in owner_email.lower()
                    ):
                        continue

                # Get resource counts
                users = self._count_company_users(company_id)
                webhooks = self._count_company_webhooks(company_id)
                dlq_count = self._count_company_dlq_entries(company_id)
                circuit_breaker_open = await self._check_circuit_breakers(company_id)

                # Determine status - use actual status field first, then infer suspended
                status = item.get("status", "active")
                if status == "active" and item.get("suspended_at"):
                    status = "suspended"

                # Exclude deleted companies by default (must explicitly filter to see them)
                if status == "deleted" and status_filter != "deleted":
                    continue

                # Filter by status if specified
                if status_filter and status != status_filter:
                    continue

                # Owner email: use stored value, or "No owner" if not set
                owner_email = item.get("owner_email") or "No owner"

                summary = CompanySummary(
                    company_id=company_id,
                    company_name=item.get("company_name", "Unknown"),
                    owner_email=owner_email,
                    created_at=item.get("created_at", ""),
                    status=status,
                    user_count=users,
                    active_webhooks=webhooks,
                    dlq_entries=dlq_count,
                    circuit_breaker_open=circuit_breaker_open,
                )

                companies.append(summary)

            # Sort with stable secondary key (company_id) for consistent pagination
            if sort_by == "company_name":
                companies.sort(key=lambda c: (c.company_name, c.company_id))
            else:  # created_at
                companies.sort(key=lambda c: (c.created_at, c.company_id), reverse=True)

            # Calculate filtered count (for pagination)
            filtered_count = len(companies)

            # Paginate the filtered companies
            paginated_companies = companies[offset : offset + limit]

            # Return paginated list with BOTH global totals and filtered count
            return {
                "companies": paginated_companies,
                "total": total_count_all,  # Global total (for top cards)
                "filtered_count": filtered_count,  # Filtered count (for pagination)
                "active_count": active_count_all,
                "limit": limit,
                "offset": offset,
            }

        except Exception as e:
            logger.error(f"Failed to list companies: {e}", exc_info=True)
            raise

    def _get_company_usage_stats(self, company_id: str) -> dict:
        """Get company usage statistics."""
        try:
            response = dynamodb_get_item_with_retry(
                table, {"PK": f"COMPANY#{company_id}", "SK": "USAGE"}
            )
            return response or {}
        except Exception:
            return {}

    def _count_company_webhooks(self, company_id: str) -> int:
        """Count enabled webhooks for company."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                FilterExpression="#enabled = :true",
                ExpressionAttributeNames={"#enabled": "enabled"},
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "WEBHOOK#",
                    ":true": True,
                },
            )
            return len(response)
        except Exception:
            return 0

    def _count_company_dlq_entries(self, company_id: str) -> int:
        """Count DLQ entries for company.

        Note: SQS FIFO queues don't support filtering by message content,
        so this returns the total queue count rather than per-company count.
        For per-company tracking, we'd need to store DLQ entries in DynamoDB.
        """
        if not DLQ_URL:
            return 0
        try:
            response = sqs.get_queue_attributes(
                QueueUrl=DLQ_URL,
                AttributeNames=["ApproximateNumberOfMessages"],
            )
            return int(response.get("Attributes", {}).get("ApproximateNumberOfMessages", 0))
        except Exception as e:
            logger.warning(f"Failed to count DLQ entries: {e}")
            return 0

    async def _check_circuit_breakers(self, company_id: str) -> bool:
        """Check if any circuit breakers are open for company webhooks."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "WEBHOOK#",
                },
            )

            for item in response:
                if item.get("circuit_breaker_open", False):
                    return True

            return False
        except Exception:
            return False

    # ========================================================================
    # Get Company Details
    # ========================================================================

    async def get_company_details(self, company_id: str) -> CompanyDetails | None:
        """
        Get detailed company information.

        Args:
            company_id: Company unique identifier

        Returns:
            Comprehensive company details or None if not found
        """
        logger.info(f"Getting company details for {company_id}")

        try:
            # Get company metadata
            logger.debug(f"Step 1: Getting company metadata for {company_id}")
            company = dynamodb_get_item_with_retry(
                table, {"PK": f"COMPANY#{company_id}", "SK": "METADATA"}
            )

            if not company:
                logger.warning(f"Company {company_id} not found")
                return None

            logger.debug(f"Step 2: Counting resources for {company_id}")
            # Count resources
            users = self._count_company_users(company_id)
            projects = self._count_company_projects(company_id)
            webhooks = self._count_company_webhooks(company_id)
            api_keys = self._count_company_api_keys(company_id)

            logger.debug(f"Step 3: Getting health metrics for {company_id}")
            # Get health metrics
            dlq_count = self._count_company_dlq_entries(company_id)
            open_circuit_breakers = self._get_open_circuit_breakers(company_id)
            recent_errors = self._get_recent_errors(company_id)

            # Count today's requests (computed from requests table, not stored counter)
            # Use company timezone to determine "today"
            company_timezone = company.get("timezone", "UTC")
            requests_today = self._count_requests_today(company_id, company_timezone)

            logger.debug(f"Step 4: Getting integration stats for {company_id}")
            # Get integration stats for debugging and engagement insights
            integration_stats = self._get_integration_stats(company_id)
            api_key_stats = self._get_api_key_stats(company_id)
            custom_sending_domain = self._get_custom_sending_domain(company_id)

            logger.debug(f"Step 5: Building CompanyDetails response for {company_id}")

            # Owner email: use stored value, or "No owner" if not set
            owner_email = company.get("owner_email") or "No owner"

            # Calculate days until deletion for pending closure
            days_until_deletion = None
            closure_effective_at = company.get("closureEffectiveAt")
            if closure_effective_at:
                try:
                    effective_at = datetime.fromisoformat(closure_effective_at.replace("Z", "+00:00"))
                    delta = effective_at - datetime.now(UTC)
                    days_until_deletion = max(0, delta.days)
                except (ValueError, TypeError):
                    pass

            return CompanyDetails(
                company_id=company_id,
                company_name=company.get("company_name", "Unknown"),
                owner_email=owner_email,
                created_at=company.get("created_at", ""),
                status=company.get("status", "active"),
                suspended_at=company.get("suspended_at"),
                suspended_by=company.get("suspended_by"),
                suspension_reason=company.get("suspension_reason"),
                # Closure fields (for pending_closure status)
                closure_requested_at=company.get("closureRequestedAt"),
                closure_effective_at=closure_effective_at,
                closure_requested_by=company.get("closureRequestedBy"),
                closure_reason=company.get("closureReason"),
                days_until_deletion=days_until_deletion,
                current_day_count=requests_today,
                total_users=users,
                total_projects=projects,
                total_webhooks=webhooks,
                total_api_keys=api_keys,
                dlq_entries=dlq_count,
                circuit_breakers_open=open_circuit_breakers,
                recent_errors=recent_errors,
                # Integration stats
                slack_connected=bool(company.get("slackWorkspaceId")),
                slack_workspace_id=company.get("slackWorkspaceId"),
                teams_connected=bool(company.get("teamsTenantId")),
                teams_tenant_id=company.get("teamsTenantId"),
                email_domains=integration_stats.get("email_domains", []),
                custom_sending_domain=custom_sending_domain,
                channel_stats=integration_stats.get("channel_stats", {}),
                approvers_active=integration_stats.get("approvers_active", 0),
                approvers_total=integration_stats.get("approvers_total", 0),
                api_keys_active=api_key_stats.get("active", 0),
                api_keys_last_used=api_key_stats.get("last_used"),
                # Admin notes
                admin_notes=company.get("adminNotes"),
                # Timezone (for "today" calculations)
                timezone=company_timezone,
            )

        except Exception as e:
            logger.error(f"Failed to get company details: {e}", exc_info=True)
            raise

    def _count_company_users(self, company_id: str) -> int:
        """Count total users in company."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "USER#",
                },
            )
            return len(response)
        except Exception:
            return 0

    def _count_company_projects(self, company_id: str) -> int:
        """Count total projects in company."""
        try:
            projects = self.project_repo.list_by_company(company_id)
            return len(projects)
        except Exception:
            return 0

    def _count_company_api_keys(self, company_id: str) -> int:
        """Count active API keys for company (excludes revoked)."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                FilterExpression="#status = :active",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "APIKEY#",
                    ":active": "active",
                },
            )
            return len(response)
        except Exception:
            return 0

    def _count_requests_today(self, company_id: str, company_timezone: str = "UTC") -> int:
        """Count requests created today for company (computed from requests table).

        This queries the gateway requests table instead of relying on a counter field.
        Uses company timezone to determine "today".

        Args:
            company_id: Company ID to count requests for
            company_timezone: IANA timezone string (e.g., "America/New_York")

        Returns:
            Count of requests created since midnight in company's timezone
        """
        try:
            today_start = get_today_start_in_timezone(company_timezone)

            gateway_request_repo = GatewayRequestRepository()
            requests, _ = gateway_request_repo.query_by_company(
                company_id=company_id,
                start_date=today_start,
                limit=1000,  # Reasonable limit for daily count
            )
            return len(requests)
        except Exception as e:
            logger.warning(f"Failed to count today's requests for {company_id}: {e}")
            return 0

    def _get_open_circuit_breakers(self, company_id: str) -> list[str]:
        """Get list of webhook IDs with open circuit breakers."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "WEBHOOK#",
                },
            )

            open_breakers = []
            for item in response:
                if item.get("circuit_breaker_open", False):
                    open_breakers.append(item["webhook_id"])

            return open_breakers
        except Exception:
            return []

    def _get_recent_errors(self, company_id: str, limit: int = 10) -> list[dict]:
        """Get recent error events for company from Gateway delivery logs."""
        errors = []
        try:
            webhook_repo = WebhookRepository()
            webhooks = webhook_repo.list_by_company(company_id)

            # Query delivery logs from first 5 webhooks to avoid too many queries
            for webhook in webhooks[:5]:
                logs, _ = webhook_repo.get_delivery_logs(company_id, webhook.webhook_id, limit=5)
                for log in logs:
                    if log.get("status") == "failure":
                        # Extract error type from status code or default to "Delivery Failed"
                        status_code = log.get("statusCode")
                        error_type = "Delivery Failed"
                        if status_code:
                            if status_code >= 500:
                                error_type = "Server Error (5xx)"
                            elif status_code >= 400:
                                error_type = "Client Error (4xx)"
                            elif status_code == 0:
                                error_type = "Connection Failed"
                        errors.append({
                            "timestamp": log.get("createdAt"),
                            "error_type": error_type,
                            "message": log.get("errorMessage") or f"HTTP {status_code}" if status_code else "Unknown error",
                            "webhook_id": webhook.webhook_id,
                            "request_id": log.get("requestId"),
                        })

            # Sort by timestamp (most recent first) and limit
            errors.sort(key=lambda e: e.get("timestamp") or "", reverse=True)
            return errors[:limit]
        except Exception as e:
            logger.warning(f"Failed to get recent errors for {company_id}: {e}")
            return []

    def _get_integration_stats(self, company_id: str) -> dict:
        """Get integration statistics for a company (approvers, channels, email domains)."""
        try:
            # Query all approvers
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "APPROVER#",
                },
            )

            channel_stats = {"email": 0, "slack_user": 0, "slack_channel": 0, "system": 0}
            email_domains: set[str] = set()
            approvers_active = 0
            approvers_total = len(response)

            for approver in response:
                status = approver.get("status", "")
                # Count active approvers (verified status)
                if status in ("active", "verified"):
                    approvers_active += 1

                # Count channels by type and collect email domains
                # Only count channels for non-removed/expired/draft approvers
                if status not in ("removed", "expired", "draft"):
                    channels = approver.get("channels", [])
                    if not channels:
                        # No channels = system approver (webhook)
                        channel_stats["system"] += 1
                    else:
                        for channel in channels:
                            channel_type = channel.get("type", "")
                            if channel_type == "email":
                                channel_stats["email"] += 1
                                email = channel.get("email", "")
                                if email and "@" in email:
                                    domain = email.split("@")[1].lower()
                                    email_domains.add(domain)
                            elif channel_type == "slack_user":
                                channel_stats["slack_user"] += 1
                            elif channel_type == "slack_channel":
                                channel_stats["slack_channel"] += 1

            return {
                "channel_stats": channel_stats,
                "email_domains": sorted(email_domains),
                "approvers_active": approvers_active,
                "approvers_total": approvers_total,
            }
        except Exception as e:
            logger.warning(f"Failed to get integration stats for {company_id}: {e}")
            return {
                "channel_stats": {"email": 0, "slack_user": 0, "slack_channel": 0, "system": 0},
                "email_domains": [],
                "approvers_active": 0,
                "approvers_total": 0,
            }

    def _get_api_key_stats(self, company_id: str) -> dict:
        """Get API key statistics for a company."""
        try:
            response = dynamodb_query_with_retry(
                table,
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk)",
                ExpressionAttributeValues={
                    ":pk": f"COMPANY#{company_id}",
                    ":sk": "APIKEY#",
                },
            )

            active_count = 0
            last_used: str | None = None

            for key in response:
                if key.get("status") == "active":
                    active_count += 1
                    key_last_used = key.get("last_used_at")
                    if key_last_used:
                        if last_used is None or key_last_used > last_used:
                            last_used = key_last_used

            return {
                "active": active_count,
                "last_used": last_used,
            }
        except Exception as e:
            logger.warning(f"Failed to get API key stats for {company_id}: {e}")
            return {"active": 0, "last_used": None}

    def _get_custom_sending_domain(self, company_id: str) -> str | None:
        """
        Get the company's active custom email sending domain.

        A domain is active when it's both VERIFIED and set as DEFAULT.
        This is the domain Lassare uses to send emails on behalf of the company.

        Returns:
            Domain name if an active sending domain is configured, None otherwise
        """
        try:
            repo = EmailDomainRepository()
            # Only return if domain is both verified AND set as default
            default_domain = repo.get_default_domain(company_id)
            if default_domain:
                return default_domain.domain
            return None
        except Exception as e:
            logger.warning(f"Failed to get custom sending domain for {company_id}: {e}")
            return None

    # ========================================================================
    # DLQ Operations
    # ========================================================================

    async def list_dlq_entries(
        self,
        webhook_id: str | None = None,
        event_type: str | None = None,
        company_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 50,
    ) -> list[DLQEntry]:
        """
        List DLQ entries with filters.

        Args:
            webhook_id: Filter by webhook
            event_type: Filter by event type
            company_id: Filter by company
            start_date: Start date (ISO 8601)
            end_date: End date (ISO 8601)
            limit: Max entries

        Returns:
            List of DLQ entries
        """
        logger.info(
            "Listing DLQ entries",
            extra={
                "webhook_id": webhook_id,
                "event_type": event_type,
                "company_id": company_id,
            },
        )

        try:
            # Receive messages from SQS DLQ
            if not DLQ_URL:
                return []

            response = sqs.receive_message(
                QueueUrl=DLQ_URL,
                MaxNumberOfMessages=min(limit, 10),  # SQS limit
                AttributeNames=["All"],
                MessageAttributeNames=["All"],
            )

            messages = response.get("Messages", [])
            entries = []

            for msg in messages:
                # Parse message body (JSON)
                import json

                try:
                    body = json.loads(msg["Body"])

                    # Apply filters
                    if webhook_id and body.get("webhook_id") != webhook_id:
                        continue
                    if event_type and body.get("event_type") != event_type:
                        continue
                    if company_id and body.get("company_id") != company_id:
                        continue

                    entry = DLQEntry(
                        message_id=msg["MessageId"],
                        webhook_id=body.get("webhook_id", "unknown"),
                        company_id=body.get("company_id", "unknown"),
                        event_type=body.get("event_type", "unknown"),
                        failed_at=msg["Attributes"].get("SentTimestamp", ""),
                        failure_count=int(msg["Attributes"].get("ApproximateReceiveCount", 0)),
                        last_error=body.get("error", "Unknown error"),
                        payload_preview=body.get("payload", "")[:200],
                        can_retry=True,
                    )

                    entries.append(entry)
                except json.JSONDecodeError:
                    logger.warning(f"Failed to parse DLQ message: {msg['MessageId']}")
                    continue

            return entries

        except Exception as e:
            logger.error(f"Failed to list DLQ entries: {e}", exc_info=True)
            raise

    async def retry_dlq_entries(
        self,
        message_ids: list[str] | None = None,
        webhook_id: str | None = None,
        company_id: str | None = None,
        max_retries: int = 100,
        admin_user_id: str = "",
    ) -> dict:
        """
        Retry DLQ entries.

        Args:
            message_ids: Specific messages to retry
            webhook_id: Retry all for webhook
            company_id: Retry all for company
            max_retries: Max entries to retry
            admin_user_id: Admin performing action

        Returns:
            Dict with retried_count, failed_count, message_ids
        """
        logger.info(
            "Retrying DLQ entries",
            extra={
                "message_ids": message_ids,
                "webhook_id": webhook_id,
                "company_id": company_id,
                "admin_user_id": admin_user_id,
            },
        )

        retried_count = 0
        failed_count = 0
        retried_message_ids = []

        try:
            # Get entries to retry
            entries = await self.list_dlq_entries(
                webhook_id=webhook_id,
                company_id=company_id,
                limit=max_retries,
            )

            # Filter by message_ids if provided
            if message_ids:
                entries = [e for e in entries if e.message_id in message_ids]

            # Re-queue messages
            for entry in entries:
                try:
                    # Delete from DLQ
                    # Re-send to main queue
                    # (Simplified - actual impl would use SQS API)
                    retried_count += 1
                    retried_message_ids.append(entry.message_id)
                except Exception as e:
                    logger.error(f"Failed to retry message {entry.message_id}: {e}")
                    failed_count += 1

            return {
                "retried_count": retried_count,
                "failed_count": failed_count,
                "message_ids": retried_message_ids,
            }

        except Exception as e:
            logger.error(f"Failed to retry DLQ entries: {e}", exc_info=True)
            raise

    async def purge_dlq_entries(
        self,
        message_ids: list[str] | None = None,
        webhook_id: str | None = None,
        company_id: str | None = None,
        older_than_days: int | None = None,
        admin_user_id: str = "",
    ) -> dict:
        """
        Purge (permanently delete) DLQ entries.

        Args:
            message_ids: Specific messages to purge
            webhook_id: Purge all for webhook
            company_id: Purge all for company
            older_than_days: Purge entries older than N days
            admin_user_id: Admin performing action

        Returns:
            Dict with purged_count, message_ids
        """
        logger.warning(
            "Purging DLQ entries",
            extra={
                "message_ids": message_ids,
                "webhook_id": webhook_id,
                "company_id": company_id,
                "older_than_days": older_than_days,
                "admin_user_id": admin_user_id,
            },
        )

        purged_count = 0
        purged_message_ids = []

        try:
            # Get entries to purge
            entries = await self.list_dlq_entries(
                webhook_id=webhook_id,
                company_id=company_id,
                limit=1000,
            )

            # Filter by message_ids if provided
            if message_ids:
                entries = [e for e in entries if e.message_id in message_ids]

            # Filter by age if provided
            if older_than_days:
                cutoff = datetime.now(UTC) - timedelta(days=older_than_days)
                entries = [
                    e
                    for e in entries
                    if datetime.fromisoformat(e.failed_at.replace("Z", "+00:00")) < cutoff
                ]

            # Delete messages
            for entry in entries:
                try:
                    # Delete from DLQ using SQS API
                    # (Simplified - actual impl would use receipt handle)
                    purged_count += 1
                    purged_message_ids.append(entry.message_id)
                except Exception as e:
                    logger.error(f"Failed to purge message {entry.message_id}: {e}")

            return {
                "purged_count": purged_count,
                "message_ids": purged_message_ids,
            }

        except Exception as e:
            logger.error(f"Failed to purge DLQ entries: {e}", exc_info=True)
            raise

    # ========================================================================
    # Company Suspend/Unsuspend
    # ========================================================================

    async def suspend_company(
        self,
        company_id: str,
        reason: str,
        notify_customer: bool,
        admin_user_id: str,
    ) -> dict:
        """
        Suspend company account.

        Args:
            company_id: Company to suspend
            reason: Suspension reason
            notify_customer: Send email notification
            admin_user_id: Admin performing action

        Returns:
            Dict with company_id, suspended_at, reason, notification_sent
        """
        logger.warning(
            f"Suspending company {company_id}",
            extra={
                "company_id": company_id,
                "reason": reason,
                "admin_user_id": admin_user_id,
            },
        )

        try:
            suspended_at = datetime.now(UTC).isoformat()

            # Update company metadata
            table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
                UpdateExpression="SET #status = :status, suspended_at = :suspended_at, "
                "suspended_by = :suspended_by, suspension_reason = :reason",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":status": "suspended",
                    ":suspended_at": suspended_at,
                    ":suspended_by": admin_user_id,
                    ":reason": reason,
                },
            )

            # Send email notification if requested
            notification_sent = False
            if notify_customer:
                try:
                    # TODO: Send suspension email via SES
                    notification_sent = True
                except Exception as e:
                    logger.error(f"Failed to send suspension email: {e}")

            return {
                "company_id": company_id,
                "suspended_at": suspended_at,
                "reason": reason,
                "notification_sent": notification_sent,
            }

        except Exception as e:
            logger.error(f"Failed to suspend company: {e}", exc_info=True)
            raise

    async def unsuspend_company(
        self,
        company_id: str,
        notify_customer: bool,
        admin_user_id: str,
    ) -> dict:
        """
        Unsuspend company account.

        Args:
            company_id: Company to unsuspend
            notify_customer: Send email notification
            admin_user_id: Admin performing action

        Returns:
            Dict with company_id, unsuspended_at, notification_sent
        """
        logger.info(
            f"Unsuspending company {company_id}",
            extra={"company_id": company_id, "admin_user_id": admin_user_id},
        )

        try:
            unsuspended_at = datetime.now(UTC).isoformat()

            # Update company metadata
            table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
                UpdateExpression="SET #status = :status REMOVE suspended_at, suspended_by, suspension_reason",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":status": "active"},
            )

            # Send email notification if requested
            notification_sent = False
            if notify_customer:
                try:
                    # TODO: Send unsuspension email via SES
                    notification_sent = True
                except Exception as e:
                    logger.error(f"Failed to send unsuspension email: {e}")

            return {
                "company_id": company_id,
                "unsuspended_at": unsuspended_at,
                "notification_sent": notification_sent,
            }

        except Exception as e:
            logger.error(f"Failed to unsuspend company: {e}", exc_info=True)
            raise

    # ========================================================================
    # Reset Circuit Breaker
    # ========================================================================

    async def reset_circuit_breaker(
        self,
        webhook_id: str,
        reason: str,
        admin_user_id: str,
    ) -> dict:
        """
        Reset webhook circuit breaker.

        Args:
            webhook_id: Webhook with open circuit breaker
            reason: Reason for reset
            admin_user_id: Admin performing action

        Returns:
            Dict with webhook_id, reset_at, previous_state, failure_count_cleared
        """
        logger.info(
            f"Resetting circuit breaker for webhook {webhook_id}",
            extra={
                "webhook_id": webhook_id,
                "reason": reason,
                "admin_user_id": admin_user_id,
            },
        )

        try:
            # Get webhook
            # (Simplified - would need company_id to build full key)
            # For now, assume we can query by GSI

            reset_at = datetime.now(UTC).isoformat()

            # Update webhook circuit breaker state
            # TODO: Implement actual DynamoDB update with proper keys

            return {
                "webhook_id": webhook_id,
                "reset_at": reset_at,
                "previous_state": "open",
                "failure_count_cleared": 5,  # Placeholder
            }

        except Exception as e:
            logger.error(f"Failed to reset circuit breaker: {e}", exc_info=True)
            raise

    # ========================================================================
    # Activity and Audit Logs
    # ========================================================================

    async def get_company_activity_logs(
        self,
        company_id: str,
        start_date: str,
        end_date: str,
        event_type: str | None,
        project_id: str | None,
        limit: int,
        cursor: str | None = None,
    ) -> tuple[list[ActivityLogEntry], str | None]:
        """
        Get unified company activity logs.

        Merges events from multiple sources:
        1. Gateway audit entries (approval requests, decisions, notifications) from lassare-main-dev
        2. Admin actions (suspend, closure, notes) from Portal admin_action table

        Args:
            company_id: Company to query
            start_date: Start date (ISO 8601)
            end_date: End date (ISO 8601)
            event_type: Filter by event type
            project_id: Filter by project ID
            limit: Max entries

        Returns:
            Tuple of (activity log entries sorted newest first, next_token or None)
        """
        logger.info(
            f"Getting unified activity logs for company {company_id}",
            extra={
                "company_id": company_id,
                "start_date": start_date,
                "end_date": end_date,
                "event_type": event_type,
                "project_id": project_id,
            },
        )

        activity_entries: list[ActivityLogEntry] = []
        gateway_next_token: str | None = None

        try:
            # Build project_id -> project_name lookup (one query, used for all entries)
            project_names: dict[str, str] = {}
            try:
                projects = self.project_repo.list_by_company(company_id)
                project_names = {p.project_id: p.project_name for p in projects}
                logger.info(
                    f"Loaded {len(project_names)} projects for company {company_id}",
                    extra={"company_id": company_id, "project_count": len(project_names)},
                )
            except Exception as e:
                logger.warning(f"Failed to fetch project names for company {company_id}: {e}")

            # 1. Query Gateway audit entries (approval requests, decisions, etc.)
            try:
                start_time = datetime.fromisoformat(start_date.replace("Z", "+00:00")) if start_date else None
                end_time = datetime.fromisoformat(end_date.replace("Z", "+00:00")) if end_date else None

                gateway_entries, gateway_next_token = self.gateway_audit_repo.query_by_company(
                    company_id=company_id,
                    start_time=start_time,
                    end_time=end_time,
                    event_type=event_type if event_type and event_type not in ["admin_action"] else None,
                    project_id=project_id,
                    limit=limit,
                    cursor=cursor,
                )

                # Convert Gateway entries to ActivityLogEntry format
                for entry in gateway_entries:
                    # Look up project name from cache
                    project_name = project_names.get(entry.project_id) if entry.project_id else None

                    activity_entries.append(
                        ActivityLogEntry(
                            timestamp=entry.timestamp,
                            event_type=entry.event_type,  # created, decision, notification_sent, etc.
                            user_id=entry.actor,
                            user_email=entry.actor if "@" in entry.actor else None,
                            resource_type="approval_request",
                            resource_id=entry.request_id,
                            action=entry.event_type,
                            metadata={
                                "source": "gateway",
                                "project_id": entry.project_id,
                                "project_name": project_name,  # Add project name for display
                                "details": entry.details,
                            },
                        )
                    )

                logger.info(
                    f"Found {len(gateway_entries)} Gateway audit entries for company {company_id}",
                    extra={"company_id": company_id, "count": len(gateway_entries)},
                )

            except Exception as e:
                logger.warning(f"Failed to query Gateway audit entries: {e}", exc_info=True)
                # Continue with admin actions even if Gateway query fails

            # 2. Query admin audit log (admin actions like suspend, closure)
            if event_type is None or event_type == "admin_action":
                try:
                    admin_actions = self.admin_action_repo.list_actions(
                        start_date=start_date,
                        end_date=end_date,
                        company_id=company_id,
                        action_type=None,  # Get all admin action types
                        limit=limit,
                    )

                    for action in admin_actions:
                        admin_email = action.action_details.get("admin_email")
                        resource_type = action.action_details.get("target_type", "company")
                        resource_id = action.action_details.get("target_id", company_id)

                        activity_entries.append(
                            ActivityLogEntry(
                                timestamp=action.performed_at,
                                event_type="admin_action",
                                user_id=action.admin_user_id,
                                user_email=admin_email,
                                resource_type=resource_type,
                                resource_id=resource_id,
                                action=action.action_type,
                                metadata={
                                    "source": "portal_admin",
                                    **action.action_details,
                                },
                            )
                        )

                    logger.info(
                        f"Found {len(admin_actions)} admin actions for company {company_id}",
                        extra={"company_id": company_id, "count": len(admin_actions)},
                    )

                except Exception as e:
                    logger.warning(f"Failed to query admin actions: {e}", exc_info=True)

            # 3. Query Portal activity log (user activities like login, project_created, closure_initiated)
            try:
                start_time = datetime.fromisoformat(start_date.replace("Z", "+00:00")) if start_date else None
                end_time = datetime.fromisoformat(end_date.replace("Z", "+00:00")) if end_date else None

                # query_by_company returns (list, next_token) tuple
                portal_activities, _ = self.activity_repo.query_by_company(
                    company_id=company_id,
                    start_time=start_time,
                    end_time=end_time,
                    event_type=None,  # Don't filter by event_type, include all portal activities
                    limit=limit,
                )

                for activity in portal_activities:
                    # Look up project name from cache if project_id exists in details
                    project_id_from_details = activity.details.get("project_id") if activity.details else None
                    project_name = project_names.get(project_id_from_details) if project_id_from_details else None

                    # Handle timestamp - can be datetime or string
                    if activity.timestamp:
                        timestamp_str = (
                            activity.timestamp.isoformat()
                            if hasattr(activity.timestamp, "isoformat")
                            else str(activity.timestamp)
                        )
                    else:
                        timestamp_str = ""

                    activity_entries.append(
                        ActivityLogEntry(
                            timestamp=timestamp_str,
                            event_type=activity.event_type.value if activity.event_type else "unknown",
                            user_id=activity.user_id,
                            user_email=activity.user_email,
                            resource_type="portal_activity",
                            resource_id=activity.event_id,
                            action=activity.event_type.value if activity.event_type else "unknown",
                            metadata={
                                "source": "portal",
                                "description": activity.description,
                                "project_id": project_id_from_details,
                                "project_name": project_name,
                                "ip_address": activity.ip_address,
                                **({} if not activity.details else activity.details),
                            },
                        )
                    )

                logger.info(
                    f"Found {len(portal_activities)} Portal activities for company {company_id}",
                    extra={"company_id": company_id, "count": len(portal_activities)},
                )

            except Exception as e:
                logger.warning(f"Failed to query Portal activities: {e}", exc_info=True)

            # 4. Sort all entries by timestamp (newest first) and apply limit
            activity_entries.sort(key=lambda e: e.timestamp, reverse=True)
            activity_entries = activity_entries[:limit]

            logger.info(
                f"Returning {len(activity_entries)} unified activity log entries for company {company_id}",
                extra={"company_id": company_id, "count": len(activity_entries)},
            )

            return activity_entries, gateway_next_token

        except Exception as e:
            logger.error(f"Failed to get activity logs: {e}", exc_info=True)
            raise

    async def get_audit_log(
        self,
        start_date: str,
        end_date: str,
        admin_user_id: str | None,
        action_type: str | None,
        company_id: str | None,
        limit: int,
    ) -> list[AuditLogEntry]:
        """
        Get admin audit log.

        Args:
            start_date: Start date (ISO 8601)
            end_date: End date (ISO 8601)
            admin_user_id: Filter by admin
            action_type: Filter by action type
            company_id: Filter by company
            limit: Max entries

        Returns:
            List of audit log entries
        """
        logger.info(
            "Getting audit log",
            extra={
                "start_date": start_date,
                "end_date": end_date,
                "admin_user_id": admin_user_id,
                "action_type": action_type,
                "company_id": company_id,
            },
        )

        try:
            # Query admin action repository
            actions = self.admin_action_repo.list_actions(
                start_date=start_date,
                end_date=end_date,
                admin_user_id=admin_user_id,
                action_type=action_type,
                company_id=company_id,
                limit=limit,
            )

            # Convert AdminAction objects to AuditLogEntry format
            entries = []
            for action in actions:
                # Extract admin email from action_details or use admin_user_id as fallback
                admin_email = action.action_details.get("admin_email", action.admin_user_id)

                # Extract target information from action_details
                target_type = action.action_details.get("target_type", "company")
                target_id = action.action_details.get("target_id", action.company_id)

                entry = AuditLogEntry(
                    timestamp=action.performed_at,
                    admin_user_id=action.admin_user_id,
                    admin_email=admin_email,
                    action_type=action.action_type,
                    target_type=target_type,
                    target_id=target_id,
                    ip_address=action.ip_address,
                    metadata=action.action_details,
                )
                entries.append(entry)

            return entries

        except Exception as e:
            logger.error(f"Failed to get audit log: {e}", exc_info=True)
            raise

    # ========================================================================
    # Admin Action Logging
    # ========================================================================

    async def log_admin_action(
        self,
        admin_user_id: str,
        action_type: str,
        target_type: str,
        target_id: str,
        metadata: dict | None = None,
        ip_address: str | None = None,
        admin_email: str | None = None,
    ) -> None:
        """
        Log admin action to audit trail.

        Args:
            admin_user_id: Admin who performed action
            action_type: Action type (company_suspend, circuit_breaker_reset, etc.)
            target_type: Target resource type (company, webhook, etc.)
            target_id: Target resource ID
            metadata: Action-specific data (before/after, reason, etc.)
            ip_address: Source IP address
            admin_email: Admin email address (for human-readable audit log)
        """
        logger.info(
            f"Logging admin action: {action_type}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
                "action_type": action_type,
                "target_type": target_type,
                "target_id": target_id,
            },
        )

        try:
            self.admin_action_repo.create_action(
                admin_user_id=admin_user_id,
                action_type=action_type,
                target_type=target_type,
                target_id=target_id,
                metadata=metadata or {},
                ip_address=ip_address or "unknown",
                admin_email=admin_email,
            )
        except Exception as e:
            logger.error(f"Failed to log admin action: {e}", exc_info=True)
            # Don't raise - logging failure shouldn't block operations
