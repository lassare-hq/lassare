"""
Decision Service

Business logic for processing human decisions on decision requests.

- DecisionService.submit_decision (atomic locking, status update, trigger callback)
- DecisionService.validate_approver (check permissions)

Responsibilities:
- Enforce atomic locking (first-response-wins)
- Validate approver permissions
- Update request and approver status
- Trigger callbacks to agent if configured
- Coordinate with audit service
"""

import logging
from datetime import UTC, datetime
from typing import Any

from src.models.decision_request import DecisionRequest
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.services.agent_callback_service import AgentCallbackService
from src.services.audit_service import AuditService, EventType
from src.utils.exceptions import ConflictError, ValidationError

logger = logging.getLogger(__name__)


class DecisionService:
    """Service for processing human decisions."""

    def __init__(
        self,
        request_repo: DecisionRequestRepository,
        approver_repo: HumanApproverRepository,
        audit_service: AuditService,
        callback_service: AgentCallbackService | None = None,
    ):
        self.request_repo = request_repo
        self.approver_repo = approver_repo
        self.audit_service = audit_service
        self.callback_service = callback_service or AgentCallbackService()

    def submit_decision(
        self, request_id: str, company_id: str, decided_by: str, decision: str, comment: str | None = None
    ) -> DecisionRequest:
        """
        Submit a human decision (approve/reject) with atomic locking.

        Implements first-response-wins pattern:
        - First valid decision atomically locks and completes the request
        - Subsequent attempts receive ConflictError

        Args:
            request_id: Decision request ID
            company_id: Company ID (for multi-tenancy)
            decided_by: User who made decision (email or slack_user ID)
            decision: Decision type (approve/reject)
            comment: Optional comment

        Returns:
            Updated DecisionRequest

        Raises:
            ValidationError: If decision is invalid
            ConflictError: If request already decided (first-response-wins)
            ForbiddenError: If user not authorized or cross-tenant access
        """
        # Validate decision
        if decision not in ["approve", "reject"]:
            raise ValidationError(f"Invalid decision: {decision}. Must be 'approve' or 'reject'")

        # Validate comment length
        if comment and len(comment) > 1000:
            raise ValidationError(f"Comment exceeds 1000 characters (got {len(comment)} characters)")

        # Validate approver permission (check if user is assigned)
        # Note: For delegated routing, this is relaxed - channel members can respond
        # Actual permission check happens in API layer via Slack conversations.members API

        # Get current timestamp
        decided_at = datetime.now(UTC).isoformat()

        # Map decision to status
        new_status = "approved" if decision == "approve" else "rejected"

        # Atomic update: Use conditional write (first-response-wins)
        try:
            updated_request = self.request_repo.update_status_atomic(
                request_id=request_id,
                company_id=company_id,
                new_status=new_status,
                decided_by=decided_by,
                decided_at=decided_at,
                rejection_comment=comment if decision == "reject" else None,
            )
        except ConflictError:
            # Request already decided - log dissenting comment if provided
            if comment:
                existing_request = self.request_repo.get(request_id, company_id)
                self.audit_service.log_event(
                    request_id=request_id,
                    company_id=company_id,
                    actor=decided_by,
                    event_type=EventType.DISSENTING_COMMENT,
                    details={
                        "decision_attempted": decision,
                        "actual_decision": existing_request.status,
                        "comment": comment,
                        "decided_by": existing_request.decided_by,
                        "decided_at": existing_request.decided_at,
                    },
                    project_id=existing_request.project_id,
                )
            raise

        # Update approver status (if approver record exists)
        try:
            self.approver_repo.update_status(
                request_id=request_id, user_id=decided_by, status=new_status, decision_made_at=decided_at
            )
        except Exception:
            # Approver record might not exist (delegated routing)
            # Log but don't fail the decision
            pass

        # Log audit entry
        self.audit_service.log_event(
            request_id=request_id,
            company_id=company_id,
            actor=decided_by,
            event_type=EventType.DECISION,
            details={"decision": decision, "status": new_status, "comment": comment, "decided_at": decided_at},
            project_id=updated_request.project_id,
        )

        # Trigger agent callback if callback_url configured
        if updated_request.callback_url:
            self.callback_service.send_decision_callback(
                request=updated_request, decision=decision, decided_by=decided_by, decided_at=decided_at
            )

        # Push decision to WebSocket if agent connected
        if updated_request.connection_id:
            try:
                from src.utils.websocket_push import push_decision_to_websocket

                push_decision_to_websocket(
                    request_id=request_id,
                    status=new_status,
                    decision={
                        "approved": decision == "approve",
                        "decided_by": decided_by,
                        "decided_at": decided_at,
                        "comment": comment,
                    },
                )
            except Exception as e:
                # Don't fail the decision if WebSocket push fails
                logger.warning(f"Failed to push decision via WebSocket for request {request_id}: {e}")

        # Update all Slack messages to show the decision
        try:
            from src.services.slack_message_service import update_all_slack_messages

            update_all_slack_messages(
                request_id=request_id,
                company_id=company_id,
                status=new_status,
                title=updated_request.title,
                decided_by=decided_by,
                comment=comment,
                environment=updated_request.environment,
            )
        except Exception as e:
            # Don't fail the decision if Slack update fails
            logger.warning(f"Failed to update Slack messages for request {request_id}: {e}")

        return updated_request

    def validate_approver(self, request_id: str, user_id: str, company_id: str) -> bool:
        """
        Validate if user is authorized to approve a request.

        For Phase 3 MVP:
        - Checks if user is in approver list for the request
        - For delegated routing (slack channels), permission verified via Slack API
          in the API layer (conversations.members check)

        Args:
            request_id: Decision request ID
            user_id: User ID (email or slack_user ID)
            company_id: Company ID (for multi-tenancy)

        Returns:
            True if authorized, False otherwise

        Raises:
            NotFoundError: If request not found
            ForbiddenError: If cross-tenant access attempted
        """
        # Get request (multi-tenancy enforced)
        self.request_repo.get(request_id, company_id)

        # Get approvers for request
        approvers = self.approver_repo.get_by_request(request_id)

        # Check if user is in approver list
        for approver in approvers:
            if approver.user_id == user_id:
                return True

        # Not found in approver list
        # For delegated routing, API layer handles Slack channel membership check
        return False

    def get_decision_status(self, request_id: str, company_id: str) -> dict[str, Any]:
        """
        Get current decision status and metadata.

        Args:
            request_id: Decision request ID
            company_id: Company ID (for multi-tenancy)

        Returns:
            Dict with status, decided_by, decided_at, and other metadata
        """
        request = self.request_repo.get(request_id, company_id)

        return {
            "request_id": request.request_id,
            "status": request.status,
            "urgency": request.urgency,
            "created_at": request.created_at,
            "expires_at": request.expires_at,
            "decided_by": request.decided_by,
            "decided_at": request.decided_at,
            "is_expired": self._is_expired(request),
            "is_pending": request.status == "pending",
        }

    def _is_expired(self, request: DecisionRequest) -> bool:
        """Check if request has expired."""
        now = datetime.now(UTC)
        expires_at = datetime.fromisoformat(request.expires_at.replace("Z", "+00:00"))
        return now >= expires_at

    def submit_answer(
        self, request_id: str, company_id: str, answered_by: str, answer: str
    ) -> DecisionRequest:
        """
        Submit an answer for an "ask" type request.

        Implements WebSocket-based answer flow for ask tool.
        Similar to submit_decision but for freeform Q&A requests.

        Args:
            request_id: Request ID (from ask tool)
            company_id: Company ID (for multi-tenancy)
            answered_by: User who answered (slack username or email)
            answer: The freeform text answer

        Returns:
            Updated DecisionRequest

        Raises:
            ValidationError: If answer is invalid
            ConflictError: If request already answered (first-response-wins)
        """
        # Validate answer
        if not answer or not answer.strip():
            raise ValidationError("Answer cannot be empty")

        if len(answer) > 3000:
            raise ValidationError(f"Answer exceeds 3000 characters (got {len(answer)} characters)")

        # Get current timestamp
        answered_at = datetime.now(UTC).isoformat()

        # Atomic update: Use conditional write (first-response-wins)
        try:
            updated_request = self.request_repo.update_status_atomic(
                request_id=request_id,
                company_id=company_id,
                new_status="answered",
                decided_by=answered_by,
                decided_at=answered_at,
                rejection_comment=answer,  # Store answer in comment field
            )
        except ConflictError:
            # Request already answered
            logger.info(f"Request {request_id} already answered")
            raise

        # Log audit entry
        self.audit_service.log_event(
            request_id=request_id,
            company_id=company_id,
            actor=answered_by,
            event_type=EventType.DECISION,  # Reuse DECISION event type
            details={
                "type": "ask_answer",
                "status": "answered",
                "answered_by": answered_by,
                "answered_at": answered_at,
                # Note: Don't log answer content for privacy
            },
            project_id=updated_request.project_id,
        )

        # Push answer to WebSocket if agent connected
        if updated_request.connection_id:
            try:
                from src.utils.websocket_push import push_decision_to_websocket

                push_decision_to_websocket(
                    request_id=request_id,
                    status="answered",
                    decision={
                        "approved": True,  # Answered = "approved" for SDK response
                        "decided_by": answered_by,
                        "decided_at": answered_at,
                        "comment": answer,  # Answer goes in comment field
                    },
                )
            except Exception as e:
                # Don't fail the answer if WebSocket push fails
                logger.warning(f"Failed to push answer via WebSocket for request {request_id}: {e}")

        # Update Slack message to show answer confirmation
        try:
            from src.services.slack_message_service import update_all_slack_messages

            update_all_slack_messages(
                request_id=request_id,
                company_id=company_id,
                status="answered",
                title=updated_request.title,
                decided_by=answered_by,
                comment=None,  # Don't show full answer in Slack update for privacy
                environment=updated_request.environment,
            )
        except Exception as e:
            # Don't fail the answer if Slack update fails
            logger.warning(f"Failed to update Slack messages for request {request_id}: {e}")

        return updated_request
