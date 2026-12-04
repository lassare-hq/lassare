"""
Slack Deauthorization Handler Lambda

Handle Slack app_uninstalled events.

Subscribes to Slack Events API:
- app_uninstalled event (workspace deauthorized the app)
- tokens_revoked event (OAuth tokens revoked)

Responsibilities:
- Mark workspace as deauthorized in SlackWorkspaceAuth
- Query pending requests using deauthorized Slack channels
- Trigger fallback notification channels for affected requests
- Emit CloudWatch metrics

Slack workspace deauthorization handling
"""

import json
import logging
from typing import Any

from src.repositories.slack_repo import SlackWorkspaceAuthRepository
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class SlackDeauthorizationHandler:
    """
    Handler for Slack deauthorization events.

    Processes Events API notifications when:
    - App is uninstalled from workspace (app_uninstalled)
    - OAuth tokens are revoked (tokens_revoked)
    """

    def __init__(self, slack_repo: SlackWorkspaceAuthRepository | None = None, request_repo: Any | None = None):
        """
        Initialize handler with repositories.

        Args:
            slack_repo: Optional SlackWorkspaceAuthRepository (created if not provided)
            request_repo: Optional DecisionRequestRepository (created if not provided)
        """
        self.slack_repo = slack_repo or SlackWorkspaceAuthRepository()
        self.request_repo = request_repo  # Optional - only used for finding affected requests

    def handle_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """
        Process Slack Events API event.

        Args:
            event: Lambda event from Slack Events API

        Returns:
            Dict with processing results
        """
        try:
            # Parse Slack event
            body = json.loads(event.get("body", "{}"))

            # Handle URL verification challenge (first-time setup)
            if body.get("type") == "url_verification":
                return {"statusCode": 200, "body": json.dumps({"challenge": body.get("challenge")})}

            # Extract event data
            event_data = body.get("event", {})
            event_type = event_data.get("type")
            team_id = body.get("team_id") or event_data.get("team_id")

            logger.info(f"Received Slack event: {event_type}", extra={"event_type": event_type, "team_id": team_id})

            # Handle deauthorization events
            if event_type == "app_uninstalled":
                return self._handle_app_uninstalled(team_id, event_data)
            elif event_type == "tokens_revoked":
                return self._handle_tokens_revoked(team_id, event_data)
            else:
                logger.info(
                    f"Ignoring non-deauth event: {event_type}", extra={"event_type": event_type, "team_id": team_id}
                )
                return {"statusCode": 200, "body": json.dumps({"status": "ignored"})}

        except Exception as e:
            logger.error(f"Error processing Slack event: {e}", extra={"error": str(e), "event": event}, exc_info=True)
            return {"statusCode": 500, "body": json.dumps({"error": "Internal server error", "message": str(e)})}

    def _handle_app_uninstalled(self, workspace_id: str, event_data: dict[str, Any]) -> dict[str, Any]:
        """
        Handle app_uninstalled event.

        Scenario:
        1. Workspace admin uninstalls Lassare Slack app
        2. Mark workspace as deauthorized
        3. Find pending requests using this workspace's channels
        4. Trigger fallback notifications

        Args:
            workspace_id: Slack workspace ID (team_id)
            event_data: Event data from Slack

        Returns:
            Response dict
        """
        try:
            # Get workspace auth before deleting (need company_id for affected requests)
            workspace_auth = self.slack_repo.get(workspace_id)

            if not workspace_auth:
                logger.error(
                    f"Workspace auth not found: {workspace_id}", extra={"workspace_id": workspace_id}
                )
                return {"statusCode": 500, "body": json.dumps({"error": "Workspace not found"})}

            # Delete workspace auth record
            self.slack_repo.delete(workspace_id=workspace_id)

            logger.warning(
                f"Workspace {workspace_id} deauthorized (app uninstalled)",
                extra={"workspace_id": workspace_id, "company_id": workspace_auth.company_id},
            )

            # Emit CloudWatch metric
            metrics.put_metric("slack.workspace.deauthorized", 1)

            # Find pending requests for this company using Slack channels
            affected_requests = self._find_affected_requests(workspace_auth.company_id)

            logger.info(
                f"Found {len(affected_requests)} pending requests affected by deauthorization",
                extra={
                    "workspace_id": workspace_id,
                    "company_id": workspace_auth.company_id,
                    "affected_count": len(affected_requests),
                },
            )

            # Update Slack messages to show workspace disconnected
            if affected_requests:
                self._update_slack_messages_after_deauth(workspace_id=workspace_id, affected_requests=affected_requests)

            # TODO: Trigger fallback channel for affected requests
            # For each affected request:
            # 1. Call FallbackService.trigger_fallback(request_id)
            # 2. FallbackService will send notification via email (fallback channel)
            # 3. Update request notification_channels to remove Slack, add Email
            #
            # Implementation pending FallbackService creation

            if affected_requests:
                logger.warning(
                    f"Fallback notifications needed for {len(affected_requests)} requests",
                    extra={
                        "workspace_id": workspace_id,
                        "affected_request_ids": [r["request_id"] for r in affected_requests[:5]],  # Log first 5
                    },
                )

            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "status": "deauthorized",
                        "workspace_id": workspace_id,
                        "affected_requests": len(affected_requests),
                    }
                ),
            }

        except Exception as e:
            logger.error(
                f"Error handling app_uninstalled: {e}",
                extra={"workspace_id": workspace_id, "error": str(e)},
                exc_info=True,
            )
            return {"statusCode": 500, "body": json.dumps({"error": str(e)})}

    def _handle_tokens_revoked(self, workspace_id: str, event_data: dict[str, Any]) -> dict[str, Any]:
        """
        Handle tokens_revoked event.

        Scenario:
        1. OAuth tokens for workspace are revoked
        2. Mark workspace as deauthorized
        3. Trigger fallback for affected requests

        Args:
            workspace_id: Slack workspace ID
            event_data: Event data from Slack

        Returns:
            Response dict
        """
        # Similar handling to app_uninstalled
        return self._handle_app_uninstalled(workspace_id, event_data)

    def _update_slack_messages_after_deauth(self, workspace_id: str, affected_requests: list[dict[str, Any]]) -> None:
        """
        Update Slack messages with disabled buttons after deauth.

        Shows "Workspace disconnected" note and disables interactive buttons
        so users know they can't use Slack to respond.

        Args:
            workspace_id: Slack workspace ID that was deauthorized
            affected_requests: List of affected requests with message info
        """
        try:
            # Note: We can't use the bot token anymore since it's been revoked
            # This function documents the intended behavior but may not work
            # in practice since the app is deauthorized

            logger.info(
                f"Attempting to update {len(affected_requests)} Slack messages after deauth",
                extra={"workspace_id": workspace_id, "count": len(affected_requests)},
            )

            for request in affected_requests:
                try:
                    request_id = request.get("request_id")
                    message_ts = request.get("slack_message_ts")
                    channel_id = request.get("slack_channel_id")

                    if not message_ts or not channel_id:
                        logger.debug(
                            f"No Slack message info for request {request_id}", extra={"request_id": request_id}
                        )
                        continue

                    # Note: This will likely fail since bot token is revoked
                    # Keeping for documentation of intended behavior
                    # In practice, users will see the original message frozen

                    logger.warning(
                        f"Cannot update Slack message for {request_id} - bot token revoked",
                        extra={"request_id": request_id, "workspace_id": workspace_id, "message_ts": message_ts},
                    )

                    # The intended Block Kit update would be:
                    # updated_blocks = [
                    #     {
                    #         "type": "section",
                    #         "text": {
                    #             "type": "mrkdwn",
                    #             "text": "⚠️ *Workspace Disconnected*\n\n"
                    #                     "This Slack workspace has been disconnected from Lassare. "
                    #                     "Please check your email for an approval link."
                    #         }
                    #     }
                    # ]
                    # slack_client.chat_update(
                    #     channel=channel_id,
                    #     ts=message_ts,
                    #     blocks=updated_blocks
                    # )

                except Exception as e:
                    logger.error(
                        f"Error updating Slack message for request: {e}",
                        extra={"request_id": request.get("request_id"), "error": str(e)},
                        exc_info=True,
                    )

            logger.info("Completed Slack message update attempt for deauth", extra={"workspace_id": workspace_id})

        except Exception as e:
            logger.error(
                f"Error in _update_slack_messages_after_deauth: {e}",
                extra={"workspace_id": workspace_id, "error": str(e)},
                exc_info=True,
            )

    def _find_affected_requests(self, company_id: str) -> list[dict[str, Any]]:
        """
        Find pending requests for company that use Slack notifications.

        Args:
            company_id: Company ID

        Returns:
            List of affected request dicts with basic info
        """
        try:
            # Query pending requests for this company
            # Filter for requests using Slack notification channels

            # TODO: Implement proper query using GSI1
            # For now, return empty list as this requires:
            # 1. Query DecisionRequestRepository for pending requests by company
            # 2. Filter for requests with notification_channels containing Slack
            # 3. Return list of {request_id, status, notification_channels}

            # Placeholder implementation
            logger.info(f"Querying pending requests for company {company_id}", extra={"company_id": company_id})

            # In production, this would be:
            # pending_requests = self.request_repo.list_by_company(
            #     company_id=company_id,
            #     status=RequestStatus.PENDING
            # )
            # slack_requests = [
            #     r for r in pending_requests
            #     if any("slack" in channel.lower() for channel in r.notification_channels)
            # ]

            return []

        except Exception as e:
            logger.error(
                f"Error finding affected requests: {e}",
                extra={"company_id": company_id, "error": str(e)},
                exc_info=True,
            )
            return []


# Lambda handler entry point
handler_instance = SlackDeauthorizationHandler()


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    AWS Lambda handler for Slack Events API.

    Args:
        event: Lambda event containing Slack event
        context: Lambda context

    Returns:
        Response dict with statusCode and body
    """
    try:
        return handler_instance.handle_event(event)

    except Exception as e:
        logger.error(f"Unhandled error in lambda_handler: {e}", extra={"error": str(e)}, exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": "Internal server error", "message": str(e)})}
