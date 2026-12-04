"""
Escalation Service

Escalation to secondary approvers.
Escalation target enforcement.

Responsibilities:
- Resolve secondary approver using precedence (request > project > company)
- Send escalation notification to secondary approver
- Log escalation events
- Handle escalation failures (alert admin)
- Enforce escalation must target Person(s) only (System approvers cannot be escalation targets)
- Skip reminders during escalation phase (already urgent)

Escalation policy and secondary approver resolution
Escalation must always target Person(s), not System approvers
"""

import logging
from datetime import UTC, datetime

from src.models.decision_request import DecisionRequest
from src.models.escalation_policy import SecondaryApprover
from src.services.agent_callback_service import AgentCallbackService
from src.services.audit_service import AuditService, EventType
from src.services.config_service import ConfigService
from src.services.notification_service import NotificationService
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class EscalationService:
    """
    Service for handling request escalations to secondary approvers.

    Implements escalation policy resolution and notification.
    """

    def __init__(
        self,
        config_service: ConfigService,
        notification_service: NotificationService,
        callback_service: AgentCallbackService | None = None,
        audit_service: AuditService | None = None,
    ):
        """
        Initialize EscalationService.

        Args:
            config_service: Service for resolving escalation policies
            notification_service: Service for sending notifications
            callback_service: Service for agent callbacks
            audit_service: Service for audit logging
        """
        self.config_service = config_service
        self.notification_service = notification_service
        self.callback_service = callback_service or AgentCallbackService()
        self.audit_service = audit_service or AuditService()

    def escalate_to_secondary(self, request: DecisionRequest) -> bool:
        """
        Escalate request to secondary approver.

        Resolution precedence:
        1. Request-level fallback_approver (highest)
        2. ProjectSettings.escalation_policy.secondary_approver
        3. CompanySettings.default_escalation_policy.secondary_approver
        4. None → Mark escalation_failed, alert admin

        Args:
            request: DecisionRequest to escalate

        Returns:
            True if escalation sent successfully, False if failed
        """
        try:
            logger.info(
                f"Escalating request {request.request_id} to secondary approver",
                extra={
                    "request_id": request.request_id,
                    "company_id": request.company_id,
                    "project_id": request.project_id,
                    "urgency": request.urgency,
                },
            )

            # Resolve secondary approver with precedence
            secondary_approver = self.config_service.resolve_secondary_approver(
                project_id=request.project_id,
                company_id=request.company_id,
                request_level_fallback=request.fallback_approver,
            )

            if not secondary_approver:
                # No secondary approver configured → Escalation failed
                logger.error(
                    f"Escalation failed for request {request.request_id}: No secondary approver configured",
                    extra={
                        "request_id": request.request_id,
                        "company_id": request.company_id,
                        "project_id": request.project_id,
                    },
                )

                # Mark escalation_failed in audit log
                # TODO: AuditService.log_event(event_type="escalation_failed", ...)

                # Alert admin
                self._alert_admin_escalation_failed(request)

                metrics.put_metric("escalation.failed.no_approver", 1)
                return False

            # Escalation targets must be Person type
            if secondary_approver.is_system_type():
                logger.error(
                    f"Escalation failed for request {request.request_id}: "
                    f"System approver ({secondary_approver.approver_type.value}) cannot be escalation target",
                    extra={
                        "request_id": request.request_id,
                        "company_id": request.company_id,
                        "project_id": request.project_id,
                        "secondary_approver": secondary_approver.to_string(),
                        "reason": "system_approver_not_allowed",
                    },
                )

                # Alert admin about misconfiguration
                self._alert_admin_escalation_failed(request)

                metrics.put_metric("escalation.failed.system_approver_target", 1)
                return False

            # Send escalation notification
            logger.info(
                f"Escalating {request.request_id} to {secondary_approver.to_string()}",
                extra={"request_id": request.request_id},
            )
            success = self._send_escalation_notification(request=request, secondary_approver=secondary_approver)

            if success:
                # Mark escalation as sent
                self._mark_escalation_sent(request.request_id, request.company_id)

                # Send callback to agent if configured
                escalated_at = datetime.now(UTC).isoformat()
                if request.callback_url:
                    self.callback_service.send_escalated_callback(
                        request=request, escalated_to=secondary_approver.to_string(), escalated_at=escalated_at
                    )

                # Log audit event for escalation
                try:
                    self.audit_service.log_event(
                        request_id=request.request_id,
                        company_id=request.company_id,
                        event_type=EventType.ESCALATED,
                        actor="system",
                        details={
                            "escalated_to": secondary_approver.to_string(),
                            "escalate_at": request.escalate_at.isoformat() if request.escalate_at else None,
                            "urgency": request.urgency,
                        },
                        project_id=request.project_id,
                    )
                except Exception as e:
                    # Don't fail escalation if audit logging fails
                    logger.error(f"Failed to log escalation audit event: {e}", exc_info=True)

                logger.info(
                    f"Escalation sent successfully for request {request.request_id}",
                    extra={"request_id": request.request_id, "secondary_approver": secondary_approver.to_string()},
                )
                metrics.put_metric("escalation.sent", 1)
                return True
            else:
                logger.error(
                    f"Failed to send escalation notification for request {request.request_id}",
                    extra={"request_id": request.request_id},
                )
                metrics.put_metric("escalation.send_failed", 1)
                return False

        except Exception as e:
            logger.error(
                f"Error escalating request {request.request_id}: {e}",
                extra={"request_id": request.request_id, "error": str(e)},
                exc_info=True,
            )
            metrics.put_metric("escalation.error", 1)
            return False

    def _send_escalation_notification(self, request: DecisionRequest, secondary_approver: SecondaryApprover) -> bool:
        """
        Send escalation notification to secondary approver.

        Converts SecondaryApprover to NotificationTarget and sends via NotificationService.

        Args:
            request: DecisionRequest being escalated
            secondary_approver: SecondaryApprover to notify

        Returns:
            True if notification sent successfully
        """
        try:
            # Convert SecondaryApprover to notification target
            from src.connectors.base import NotificationTarget

            # Map approver type to target type
            target_type_map = {
                "email": "email",
                "slack": "slack_channel",
                "slack_user": "slack_user",
                "webhook": "webhook",
            }

            target_type = target_type_map.get(secondary_approver.approver_type.value)
            if not target_type:
                logger.error(
                    f"Invalid secondary approver type: {secondary_approver.approver_type}",
                    extra={"request_id": request.request_id},
                )
                return False

            target = NotificationTarget(target_type=target_type, target_id=secondary_approver.approver_value)

            # Send escalation notification
            # NotificationService should format message with "Escalation" indicator
            result = self.notification_service.send_escalation_notification(request=request, target=target)

            return result

        except Exception as e:
            logger.error(
                f"Error sending escalation notification: {e}",
                extra={"request_id": request.request_id, "error": str(e)},
                exc_info=True,
            )
            return False

    def _alert_admin_escalation_failed(self, request: DecisionRequest) -> None:
        """
        Alert admin that escalation failed due to missing secondary approver.

        This should send a high-priority alert to company admins.

        Args:
            request: DecisionRequest that failed escalation
        """
        logger.critical(
            f"ALERT: Escalation failed for request {request.request_id} - no secondary approver configured",
            extra={
                "request_id": request.request_id,
                "company_id": request.company_id,
                "project_id": request.project_id,
                "urgency": request.urgency,
                "alert_type": "escalation_failed",
            },
        )

        # TODO: Send alert to company admin via priority channel
        # Could use NotificationService with admin target, or send to PagerDuty/Opsgenie

        metrics.put_metric("escalation.admin_alert_sent", 1)

    def _mark_escalation_sent(self, request_id: str, company_id: str) -> None:
        """
        Mark escalation as sent in DynamoDB.

        Updates request with escalation_sent=True flag and escalated_at timestamp.

        Args:
            request_id: Request ID
            company_id: Company ID for tenant isolation
        """
        from src.repositories.request_repo import DecisionRequestRepository

        request_repo = DecisionRequestRepository()
        escalated_at = datetime.now(UTC).isoformat()
        request_repo.mark_escalation_sent(
            request_id=request_id,
            company_id=company_id,
            escalated_at=escalated_at,
        )
