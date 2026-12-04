"""
Timeout Service

Timeout monitoring, reminders, and request expiry.
Skip reminders for System Approver requests.

Responsibilities:
- Monitor pending requests for timeout events (reminder, escalation, expiry)
- Trigger reminder notifications
- Expire requests and trigger callbacks
- Integrate with EscalationService for secondary approver notifications
- Skip reminders for System Approver policies (reminders are pointless for automated systems)

Urgency-based timeout and escalation behavior
Agent callback notifications with HMAC-SHA256 signatures
System Approver policies skip reminders
"""

import logging
from datetime import UTC, datetime
from typing import Optional

from src.models.decision_request import DecisionRequest
from src.repositories.request_repo import DecisionRequestRepository
from src.services.agent_callback_service import AgentCallbackService
from src.services.audit_service import AuditService, EventType
from src.services.escalation_service import EscalationService
from src.services.notification_service import NotificationService
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class TimeoutService:
    """
    Service for monitoring and handling request timeouts.

    Implements reminder, escalation, and expiry logic.
    """

    def __init__(
        self,
        request_repo: DecisionRequestRepository,
        notification_service: NotificationService,
        escalation_service: Optional["EscalationService"] = None,
        callback_service: AgentCallbackService | None = None,
        audit_service: AuditService | None = None,
    ):
        """
        Initialize TimeoutService.

        Args:
            request_repo: Repository for decision requests
            notification_service: Service for sending notifications
            escalation_service: Service for escalation (optional, circular dependency)
            callback_service: Service for agent callbacks
            audit_service: Service for audit logging
        """
        self.request_repo = request_repo
        self.notification_service = notification_service
        self.escalation_service = escalation_service
        self.callback_service = callback_service or AgentCallbackService()
        self.audit_service = audit_service or AuditService()

    def monitor_requests(self, batch_size: int = 100) -> dict[str, int]:
        """
        Monitor pending requests for timeout events.

        Checks pending requests for:
        - expires_at reached → expire request
        - escalate_at reached → trigger escalation
        - reminder_at reached → trigger reminder

        Optimization: Uses separate optimized queries that filter at database level
        instead of fetching all pending requests and filtering in Python.

        This method is called by a scheduled Lambda (EventBridge cron).

        Args:
            batch_size: Number of requests to process per batch

        Returns:
            Dict with counts of reminders, escalations, and expiries processed
        """
        current_time = datetime.now(UTC)
        current_time_iso = current_time.isoformat()
        stats = {"reminders_sent": 0, "escalations_triggered": 0, "requests_expired": 0, "requests_failed": 0, "errors": 0}

        try:
            # IMPORTANT: Process in order of timeline percentage (50% → 80% → 100%)
            # Expiry MUST be last because it changes status from "pending" to "expired"
            # which would prevent escalation/reminder queries from finding the request.

            # 1. Process reminders FIRST (50% of timeout window)
            reminder_requests = self.request_repo.query_pending_for_reminder(
                current_time=current_time_iso,
                limit=batch_size,
            )

            logger.info(
                f"Found {len(reminder_requests)} requests needing reminder",
                extra={"count": len(reminder_requests)},
            )

            for request in reminder_requests:
                try:
                    # Skip reminders for ask requests (Feature 004) - reminders are for approval workflows only
                    is_ask_request = request.context_payload.get("request_type") == "ask" if request.context_payload else False
                    if is_ask_request:
                        logger.debug(f"Skipping reminder for ask request {request.request_id}")
                        continue

                    if self.trigger_reminder(request):
                        stats["reminders_sent"] += 1
                    else:
                        stats["errors"] += 1
                except Exception as e:
                    logger.error(
                        f"Error sending reminder for request {request.request_id}: {e}",
                        extra={"request_id": request.request_id, "error": str(e)},
                        exc_info=True,
                    )
                    stats["errors"] += 1

            # 2. Process escalations SECOND (80% of timeout window)
            escalation_requests = self.request_repo.query_pending_for_escalation(
                current_time=current_time_iso,
                limit=batch_size,
            )

            logger.info(
                f"Found {len(escalation_requests)} requests needing escalation",
                extra={"count": len(escalation_requests)},
            )

            for request in escalation_requests:
                try:
                    # Skip escalation for ask requests (Feature 004) - escalation is for approval workflows only
                    is_ask_request = request.context_payload.get("request_type") == "ask" if request.context_payload else False
                    if is_ask_request:
                        logger.debug(f"Skipping escalation for ask request {request.request_id}")
                        continue

                    if self._trigger_escalation(request):
                        stats["escalations_triggered"] += 1
                    else:
                        stats["errors"] += 1
                except Exception as e:
                    logger.error(
                        f"Error escalating request {request.request_id}: {e}",
                        extra={"request_id": request.request_id, "error": str(e)},
                        exc_info=True,
                    )
                    stats["errors"] += 1

            # 3. Process expiries LAST (100% of timeout window)
            # This changes status to "expired" so must come after other processing
            expired_requests = self.request_repo.query_pending_needing_action(
                current_time=current_time_iso,
                limit=batch_size,
            )

            logger.info(
                f"Found {len(expired_requests)} expired requests to process",
                extra={"count": len(expired_requests)},
            )

            for request in expired_requests:
                try:
                    if self.expire_request(request):
                        # Track expired vs failed based on delivery_blocked
                        if request.delivery_blocked:
                            stats["requests_failed"] += 1
                        else:
                            stats["requests_expired"] += 1
                    else:
                        stats["errors"] += 1
                except Exception as e:
                    logger.error(
                        f"Error processing request {request.request_id}: {e}",
                        extra={"request_id": request.request_id, "error": str(e)},
                        exc_info=True,
                    )
                    stats["errors"] += 1

            # Emit metrics
            metrics.put_metric("timeout.reminders_sent", stats["reminders_sent"])
            metrics.put_metric("timeout.escalations_triggered", stats["escalations_triggered"])
            metrics.put_metric("timeout.requests_expired", stats["requests_expired"])
            metrics.put_metric("timeout.requests_failed", stats["requests_failed"])

            logger.info(f"Timeout monitoring complete: {stats}", extra=stats)

            return stats

        except Exception as e:
            logger.error(f"Error in monitor_requests: {e}", exc_info=True)
            return stats

    def trigger_reminder(self, request: DecisionRequest) -> bool:
        """
        Send reminder notification for pending request.

        Re-sends notification to original assignees with "Reminder" indicator.
        Only ONE reminder is sent per request.

        Skips reminders for System Approver policies.
        Reminders are pointless for automated systems like ServiceNow/Jira.

        Args:
            request: DecisionRequest to remind

        Returns:
            True if reminder sent successfully (or skipped for System Approver)
        """
        try:
            # Skip reminders for System Approver policies
            if self._should_skip_reminder(request):
                logger.info(
                    f"Skipping reminder for System Approver request {request.request_id}",
                    extra={
                        "request_id": request.request_id,
                        "company_id": request.company_id,
                        "policy_id": request.policy_id,
                        "reason": "system_approver_policy",
                    },
                )
                # Mark reminder as "sent" to prevent duplicate checks
                self._mark_reminder_sent(request.request_id, request.company_id)
                metrics.put_metric("timeout.reminder.skipped_system_approver", 1)
                return True  # Treated as success (reminder was intentionally skipped)

            logger.info(
                f"Sending reminder for request {request.request_id}",
                extra={"request_id": request.request_id, "company_id": request.company_id, "urgency": request.urgency},
            )

            # Re-send notification with reminder flag
            # NotificationService should add "Reminder: Decision still pending" to message
            result = self.notification_service.send_reminder_notification(request=request)

            if result:
                # Mark reminder as sent AFTER successful send
                # Note: If marking fails, duplicate reminders are acceptable (better than no reminder)
                self._mark_reminder_sent(request.request_id, request.company_id)
                metrics.put_metric("timeout.reminder.sent", 1)
                logger.info(f"Reminder sent for request {request.request_id}", extra={"request_id": request.request_id})

                # Log audit event for reminder sent
                try:
                    self.audit_service.log_event(
                        request_id=request.request_id,
                        company_id=request.company_id,
                        event_type=EventType.REMINDER_SENT,
                        actor="system",
                        details={
                            "urgency": request.urgency,
                            "reminder_at": request.reminder_at.isoformat() if request.reminder_at else None,
                        },
                        project_id=request.project_id,
                    )
                except Exception as e:
                    # Don't fail reminder if audit logging fails
                    logger.error(f"Failed to log reminder_sent audit event: {e}", exc_info=True)

                return True
            else:
                metrics.put_metric("timeout.reminder.failed", 1)
                logger.warning(
                    f"Failed to send reminder for request {request.request_id}",
                    extra={"request_id": request.request_id},
                )
                return False

        except Exception as e:
            logger.error(
                f"Error sending reminder for request {request.request_id}: {e}",
                extra={"request_id": request.request_id, "error": str(e)},
                exc_info=True,
            )
            metrics.put_metric("timeout.reminder.error", 1)
            return False

    def expire_request(self, request: DecisionRequest) -> bool:
        """
        Mark request as expired or failed and trigger callback.

        If delivery_blocked is True, the request transitions to "failed" (never delivered).
        Otherwise, it transitions to "expired" (delivered but no response).

        Steps:
        1. Determine target status (failed if delivery_blocked, otherwise expired)
        2. Update status
        3. Log audit event
        4. Send callback to agent (if callback_url configured) with HMAC-SHA256 signature
        5. Update Slack messages if applicable

        Args:
            request: DecisionRequest to expire/fail

        Returns:
            True if processed successfully
        """
        try:
            # Determine target status based on delivery_blocked
            # Requests that were never delivered should be "failed", not "expired"
            if request.delivery_blocked:
                target_status = "failed"
                event_type = EventType.FAILED
                logger.info(
                    f"Failing request {request.request_id} (delivery was blocked)",
                    extra={
                        "request_id": request.request_id,
                        "company_id": request.company_id,
                        "failure_reason": request.failure_reason,
                    },
                )
            else:
                target_status = "expired"
                event_type = EventType.EXPIRED
                logger.info(
                    f"Expiring request {request.request_id}",
                    extra={
                        "request_id": request.request_id,
                        "company_id": request.company_id,
                        "urgency": request.urgency,
                    },
                )

            # Update status
            self.request_repo.update_status(
                request_id=request.request_id, status=target_status, company_id=request.company_id
            )

            # Log audit event
            try:
                # expires_at can be string (from DB) or datetime - handle both
                expires_at_str = (
                    request.expires_at if isinstance(request.expires_at, str)
                    else request.expires_at.isoformat() if request.expires_at else None
                )
                details = {
                    "expires_at": expires_at_str,
                    "urgency": request.urgency,
                }
                if target_status == "failed":
                    details["failed_at"] = datetime.now(UTC).isoformat()
                    details["failure_reason"] = request.failure_reason or "delivery_blocked"
                else:
                    details["expired_at"] = datetime.now(UTC).isoformat()

                self.audit_service.log_event(
                    request_id=request.request_id,
                    company_id=request.company_id,
                    event_type=event_type,
                    actor="system",
                    details=details,
                    project_id=request.project_id,
                )
            except Exception as e:
                # Don't fail the operation if audit logging fails
                logger.error(f"Failed to log {target_status} audit event: {e}", exc_info=True)

            # Send callback if configured
            if request.callback_url:
                now = datetime.now(UTC).isoformat()
                if target_status == "failed":
                    self.callback_service.send_failed_callback(
                        request=request,
                        failed_at=now,
                        failure_reason=request.failure_reason or "delivery_blocked",
                    )
                else:
                    self.callback_service.send_expired_callback(request=request, expired_at=now)

            # Push status to WebSocket if agent connected
            if request.connection_id:
                try:
                    from src.utils.websocket_push import push_decision_to_websocket

                    push_decision_to_websocket(
                        request_id=request.request_id,
                        status=target_status,
                        decision={
                            "approved": False,
                            "expired_at" if target_status == "expired" else "failed_at": datetime.now(UTC).isoformat(),
                            "reason": request.failure_reason if target_status == "failed" else "timeout",
                        },
                    )
                except Exception as e:
                    # Don't fail the operation if WebSocket push fails
                    logger.warning(f"Failed to push {target_status} via WebSocket for request {request.request_id}: {e}")

            # Update all Slack messages to show status
            # Feature 004: Check if this is an ask-type request and handle differently
            is_ask_request = request.context_payload.get("request_type") == "ask" if request.context_payload else False

            if is_ask_request and request.ask_slack_channel and request.ask_slack_ts:
                # Ask request: update the DM with timeout blocks using bot token
                try:
                    from src.services.ask_slack_service import build_timeout_blocks, update_message_with_bot_token

                    timeout_blocks = build_timeout_blocks(
                        request_id=request.request_id,
                        question_text=request.title or "Question",
                    )
                    result = update_message_with_bot_token(
                        company_id=request.company_id,
                        channel_id=request.ask_slack_channel,
                        message_ts=request.ask_slack_ts,
                        blocks=timeout_blocks,
                        text="Question expired",
                    )
                    if result.get("ok"):
                        logger.info(f"Updated ask Slack message for expired request {request.request_id}")
                    else:
                        logger.warning(f"Failed to update ask Slack message for {request.request_id}: {result.get('error')}")
                except Exception as e:
                    # Don't fail the operation if Slack update fails
                    logger.warning(f"Failed to update ask Slack message for {target_status} request {request.request_id}: {e}")
            else:
                # Standard approval request: use existing update logic
                try:
                    from src.services.slack_message_service import update_all_slack_messages

                    update_all_slack_messages(
                        request_id=request.request_id,
                        company_id=request.company_id,
                        status=target_status,
                        title=request.title,
                        environment=request.environment,
                    )
                except Exception as e:
                    # Don't fail the operation if Slack update fails
                    logger.warning(f"Failed to update Slack messages for {target_status} request {request.request_id}: {e}")

            metrics.put_metric(f"timeout.{target_status}", 1)
            logger.info(
                f"Request {request.request_id} marked as {target_status}",
                extra={"request_id": request.request_id, "status": target_status},
            )

            return True

        except Exception as e:
            logger.error(
                f"Error processing request {request.request_id}: {e}",
                extra={"request_id": request.request_id, "error": str(e)},
                exc_info=True,
            )
            metrics.put_metric("timeout.expire.error", 1)
            return False

    def _trigger_escalation(self, request: DecisionRequest) -> bool:
        """
        Trigger escalation to secondary approver.

        Delegates to EscalationService.

        Args:
            request: DecisionRequest to escalate

        Returns:
            True if escalation triggered successfully
        """
        if not self.escalation_service:
            logger.warning(
                f"EscalationService not configured, cannot escalate request {request.request_id}",
                extra={"request_id": request.request_id},
            )
            return False

        return self.escalation_service.escalate_to_secondary(request)

    # NOTE: query optimization removed _get_pending_requests, _is_already_escalated, _is_reminder_sent
    # as filtering is now done at database level in query_pending_for_* methods

    def _mark_reminder_sent(self, request_id: str, company_id: str | None = None) -> None:
        """Mark reminder as sent in DynamoDB."""
        # Note: company_id is needed for the repository method but we need to get it
        # from the request context if not provided
        if company_id:
            self.request_repo.mark_reminder_sent(request_id=request_id, company_id=company_id)

    def _should_skip_reminder(self, request: DecisionRequest) -> bool:
        """
        Check if reminders should be skipped for this request.

        Reminders are skipped when:
        1. System Approver policies (reminders pointless for automated systems)
        2. Escalation phase has started (already urgent, no more reminders needed)

        Args:
            request: DecisionRequest to check

        Returns:
            True if reminder should be skipped
        """
        # Skip reminders if escalation has already been sent
        # Once escalated, the situation is already urgent - no need for reminders
        if request.escalation_sent:
            logger.info(
                f"Skipping reminder for request {request.request_id} - escalation already sent",
                extra={
                    "request_id": request.request_id,
                    "company_id": request.company_id,
                    "reason": "escalation_phase_active",
                },
            )
            return True

        # Skip reminders for System Approver policies
        # System Approvers are automated systems (ServiceNow, Jira)
        # Reminders are pointless for machines
        if not request.policy_id:
            return False

        try:
            # Check the HumanApprover records to see if any use webhook channel
            # (webhook channel = System Approver)
            from src.repositories.request_repo import HumanApproverRepository

            approver_repo = HumanApproverRepository()
            approvers = approver_repo.get_by_request(request.request_id)

            # If any approver uses webhook, this is a System Approver policy
            for approver in approvers:
                if approver.user_id and approver.user_id.startswith("webhook:"):
                    logger.debug(
                        f"Request {request.request_id} has System Approver (webhook)",
                        extra={
                            "request_id": request.request_id,
                            "approver_user_id": approver.user_id[:30],  # Truncate for logging
                        },
                    )
                    return True

            return False

        except Exception as e:
            logger.warning(
                f"Error checking approver type for request {request.request_id}: {e}",
                extra={"request_id": request.request_id, "error": str(e)},
            )
            # On error, default to sending reminders (safer default)
            return False
