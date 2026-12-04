"""
Activity Service

Provides a convenient interface for logging customer portal activities.

Usage:
    from portal.backend.src.services.activity_service import activity_service

    # Log a login event
    activity_service.log_login(
        company_id="comp_123",
        user_id="user_456",
        user_email="user@example.com",
        ip_address="192.168.1.1"
    )

    # Log a project creation
    activity_service.log_project_created(
        company_id="comp_123",
        user_id="user_456",
        user_email="user@example.com",
        project_id="proj_789",
        project_name="My Project"
    )

Event Types:
- Auth: login, logout, password_changed, mfa_enabled, mfa_disabled
- Team: team_invitation_sent, team_member_joined, team_member_removed, team_role_changed
- Project: project_created, project_updated, project_deleted
- Webhook: webhook_created, webhook_updated, webhook_deleted
- API Key: api_key_created, api_key_revoked
- Settings: settings_updated
"""

import logging
from typing import Any

from portal.backend.src.models.activity import ActivityEventType
from portal.backend.src.repositories.activity_repository import ActivityRepository

logger = logging.getLogger(__name__)


class ActivityService:
    """Service for logging customer portal activities."""

    def __init__(self) -> None:
        self.repository = ActivityRepository()

    # =========================================================================
    # Auth Events
    # =========================================================================

    def log_login(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a successful login event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.LOGIN,
                description=f"User {user_email} signed in",
                ip_address=ip_address,
            )
        except Exception as e:
            # Don't fail the request if logging fails
            logger.error(f"Failed to log login activity: {e}", exc_info=True)

    def log_logout(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a logout event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.LOGOUT,
                description=f"User {user_email} signed out",
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log logout activity: {e}", exc_info=True)

    def log_password_changed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a password change event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PASSWORD_CHANGED,
                description=f"User {user_email} changed their password",
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log password change activity: {e}", exc_info=True)

    def log_email_verified(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log email verified event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_VERIFIED,
                description=f"User {user_email} verified their email",
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email verified activity: {e}", exc_info=True)

    def log_mfa_enabled(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log MFA enabled event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.MFA_ENABLED,
                description=f"User {user_email} enabled two-factor authentication",
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log MFA enabled activity: {e}", exc_info=True)

    def log_mfa_disabled(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log MFA disabled event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.MFA_DISABLED,
                description=f"User {user_email} disabled two-factor authentication",
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log MFA disabled activity: {e}", exc_info=True)

    # =========================================================================
    # Team Events
    # =========================================================================

    def log_team_invitation_sent(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        invitee_email: str,
        role: str,
        environment_access: list[str] | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a team invitation sent event."""
        try:
            details: dict[str, any] = {
                "invitee_email": invitee_email,
                "role": role,
            }
            # Only include environment_access for non-coder roles
            if environment_access and role != "coder":
                details["environment_access"] = environment_access

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAM_INVITATION_SENT,
                description=f"Invited {invitee_email} to join as {role}",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log team invitation activity: {e}", exc_info=True)

    def log_team_invitation_cancelled(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        invitee_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a team invitation cancelled event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAM_INVITATION_CANCELLED,
                description=f"Cancelled invitation for {invitee_email}",
                details={
                    "invitee_email": invitee_email,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log team invitation cancelled activity: {e}", exc_info=True)

    def log_team_member_joined(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        role: str,
        invited_by: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a team member joined event."""
        try:
            details: dict[str, Any] = {"role": role}
            if invited_by:
                details["invited_by"] = invited_by

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAM_MEMBER_JOINED,
                description=f"{user_email} joined the team as {role}",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log team member joined activity: {e}", exc_info=True)

    def log_team_member_removed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        removed_user_email: str,
        removed_by_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a team member removed event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAM_MEMBER_REMOVED,
                description=f"{removed_user_email} was removed from the team",
                details={
                    "removed_user_email": removed_user_email,
                    "removed_by": removed_by_email,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log team member removed activity: {e}", exc_info=True)

    def log_team_role_changed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        target_user_email: str,
        old_role: str,
        new_role: str,
        ip_address: str | None = None,
    ) -> None:
        """Log a team role change event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAM_ROLE_CHANGED,
                description=f"Changed {target_user_email} role from {old_role} to {new_role}",
                details={
                    "target_user_email": target_user_email,
                    "old_role": old_role,
                    "new_role": new_role,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log team role change activity: {e}", exc_info=True)

    # =========================================================================
    # Project Events
    # =========================================================================

    def log_project_created(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        project_name: str,
        environment: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a project creation event."""
        try:
            details: dict[str, Any] = {
                "project_name": project_name,
            }
            if environment:
                details["environment"] = environment

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PROJECT_CREATED,
                description=f"Created project '{project_name}'",
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log project created activity: {e}", exc_info=True)

    def log_project_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        project_name: str,
        changes: dict[str, Any] | None = None,
        ip_address: str | None = None,
        environment: str | None = None,
    ) -> None:
        """Log a project update event."""
        try:
            details: dict[str, Any] = {
                "project_name": project_name,
            }
            if environment:
                details["environment"] = environment
            if changes:
                details["changes"] = changes

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PROJECT_UPDATED,
                description=f"Updated project '{project_name}'",
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log project updated activity: {e}", exc_info=True)

    def log_project_deleted(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        project_name: str,
        ip_address: str | None = None,
        environment: str | None = None,
    ) -> None:
        """Log a project deletion event."""
        try:
            details: dict[str, Any] = {
                "project_name": project_name,
            }
            if environment:
                details["environment"] = environment

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PROJECT_DELETED,
                description=f"Deleted project '{project_name}'",
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log project deleted activity: {e}", exc_info=True)

    # =========================================================================
    # Webhook Events
    # =========================================================================

    def log_webhook_created(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        webhook_id: str,
        webhook_url: str,
        display_name: str | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
        ip_address: str | None = None,
        environment: str | None = None,
    ) -> None:
        """Log a webhook creation event."""
        try:
            # Mask the full URL for privacy
            masked_url = webhook_url[:50] + "..." if len(webhook_url) > 50 else webhook_url

            details: dict[str, Any] = {
                "webhook_id": webhook_id,
                "webhook_url": masked_url,
            }
            if display_name:
                details["display_name"] = display_name
            if project_name:
                details["project_name"] = project_name
            if environment:
                details["environment"] = environment

            # Build description with webhook name if available
            if display_name:
                description = f"Created webhook '{display_name}'"
            else:
                description = f"Created webhook for {masked_url}"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.WEBHOOK_CREATED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log webhook created activity: {e}", exc_info=True)

    def log_webhook_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        webhook_id: str,
        display_name: str | None = None,
        changes: dict[str, Any] | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
        ip_address: str | None = None,
        environment: str | None = None,
    ) -> None:
        """Log a webhook update event."""
        try:
            details: dict[str, Any] = {
                "webhook_id": webhook_id,
            }
            if display_name:
                details["display_name"] = display_name
            if project_name:
                details["project_name"] = project_name
            if environment:
                details["environment"] = environment
            if changes:
                details["changes"] = changes

            # Build description with webhook name if available
            if display_name:
                description = f"Updated webhook '{display_name}'"
            else:
                description = "Updated webhook configuration"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.WEBHOOK_UPDATED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log webhook updated activity: {e}", exc_info=True)

    def log_webhook_deleted(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        webhook_id: str,
        display_name: str | None = None,
        webhook_url: str | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
        ip_address: str | None = None,
        environment: str | None = None,
    ) -> None:
        """Log a webhook deletion event."""
        try:
            details: dict[str, Any] = {
                "webhook_id": webhook_id,
            }
            if display_name:
                details["display_name"] = display_name
            if project_name:
                details["project_name"] = project_name
            if environment:
                details["environment"] = environment
            if webhook_url:
                masked_url = webhook_url[:50] + "..." if len(webhook_url) > 50 else webhook_url
                details["webhook_url"] = masked_url

            # Build description with name and URL for audit readability
            desc_parts = ["Deleted webhook"]
            if display_name:
                desc_parts[0] = f"Deleted webhook '{display_name}'"
            if webhook_url:
                truncated_url = webhook_url[:40] + "..." if len(webhook_url) > 40 else webhook_url
                desc_parts.append(f"({truncated_url})")
            description = " ".join(desc_parts)

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.WEBHOOK_DELETED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log webhook deleted activity: {e}", exc_info=True)

    def log_circuit_breaker_reset(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        webhook_id: str,
        project_id: str | None = None,
        project_name: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a circuit breaker reset event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.CIRCUIT_BREAKER_RESET,
                description="Reset circuit breaker for webhook",
                details={
                    "webhook_id": webhook_id,
                },
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log circuit breaker reset activity: {e}", exc_info=True)

    # =========================================================================
    # API Key Events
    # =========================================================================

    def log_api_key_created(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        key_name: str,
        environment: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log an API key creation event."""
        try:
            details: dict[str, Any] = {
                "key_name": key_name,
            }
            if environment:
                details["environment"] = environment

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.API_KEY_CREATED,
                description=f"Created API key '{key_name}'",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log API key created activity: {e}", exc_info=True)

    def log_api_key_revoked(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        key_name: str,
        ip_address: str | None = None,
    ) -> None:
        """Log an API key revocation event."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.API_KEY_REVOKED,
                description=f"Revoked API key '{key_name}'",
                details={
                    "key_name": key_name,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log API key revoked activity: {e}", exc_info=True)

    # =========================================================================
    # Settings Events
    # =========================================================================

    def log_settings_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        setting_type: str,
        changes: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a settings update event."""
        try:
            details: dict[str, Any] = {
                "setting_type": setting_type,
            }
            if changes:
                details["changes"] = changes

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.SETTINGS_UPDATED,
                description=f"Updated {setting_type} settings",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log settings updated activity: {e}", exc_info=True)

    # =========================================================================
    # Company Events
    # =========================================================================

    def log_company_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        company_name: str,
        changes: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a company settings update event."""
        try:
            details: dict[str, Any] = {
                "company_name": company_name,
            }
            if changes:
                details["changes"] = changes

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.COMPANY_UPDATED,
                description=f"Updated company settings for '{company_name}'",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log company updated activity: {e}", exc_info=True)

    def log_slack_connected(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        workspace_id: str,
        workspace_name: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a Slack workspace connected event."""
        try:
            details: dict[str, Any] = {
                "workspace_id": workspace_id,
            }
            if workspace_name:
                details["workspace_name"] = workspace_name

            description = "Connected Slack workspace"
            if workspace_name:
                description = f"Connected Slack workspace '{workspace_name}'"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.SLACK_CONNECTED,
                description=description,
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log Slack connected activity: {e}", exc_info=True)

    def log_slack_disconnected(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        workspace_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log a Slack workspace disconnected event."""
        try:
            details: dict[str, Any] = {}
            if workspace_id:
                details["workspace_id"] = workspace_id

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.SLACK_DISCONNECTED,
                description="Disconnected Slack workspace",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log Slack disconnected activity: {e}", exc_info=True)

    # =========================================================================
    # Project Promotion Events
    # =========================================================================

    def log_project_promoted(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        source_project_id: str,
        source_project_name: str,
        target_project_id: str,
        target_project_name: str,
        target_action: str = "created",  # "created" or "updated"
        from_environment: str = "staging",
        to_environment: str = "production",
        ip_address: str | None = None,
    ) -> None:
        """
        Log project promotion events.

        Logs TWO audit entries:
        1. Source project: "Promoted project 'X' (proj_123) to production"
        2. Target project: "Created/Updated project 'X' (proj_456) via promotion from staging"
        """
        try:
            # Entry 1: Source project (the one being promoted FROM)
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PROJECT_PROMOTED,
                description=f"Promoted project '{source_project_name}' ({source_project_id}) to {to_environment}",
                details={
                    "project_name": source_project_name,
                    "target_project_id": target_project_id,
                    "target_project_name": target_project_name,
                    "target_action": target_action,
                    "from_environment": from_environment,
                    "to_environment": to_environment,
                },
                project_id=source_project_id,
                project_name=source_project_name,
                ip_address=ip_address,
            )

            # Entry 2: Target project (the one created/updated in production)
            action_verb = "Created" if target_action == "created" else "Updated"
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.PROJECT_PROMOTED,
                description=f"{action_verb} project '{target_project_name}' ({target_project_id}) via promotion from {from_environment}",
                details={
                    "project_name": target_project_name,
                    "source_project_id": source_project_id,
                    "source_project_name": source_project_name,
                    "action": target_action,
                    "from_environment": from_environment,
                    "to_environment": to_environment,
                },
                project_id=target_project_id,
                project_name=target_project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log project promoted activity: {e}", exc_info=True)

    # =========================================================================
    # Channel Config Events
    # =========================================================================

    def log_project_channel_config_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        project_name: str | None = None,
        action: str = "updated",
        ip_address: str | None = None,
    ) -> None:
        """Log a channel config update event."""
        try:
            description = f"Channel configuration {action} for project"
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.CHANNEL_CONFIG_UPDATED,
                description=description,
                details={
                    "action": action,
                },
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log channel config update activity: {e}", exc_info=True)

    # =========================================================================
    # Approver Events
    # =========================================================================

    def log_approver_created(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        approver_id: str,
        display_name: str,
        channels: list[dict[str, Any]] | None = None,
        ip_address: str | None = None,
        auto_verified: bool = False,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver creation event."""
        try:
            channel_summary = []
            if channels:
                for ch in channels:
                    ch_type = ch.get("type", "unknown")
                    if ch_type == "email":
                        channel_summary.append(f"email:{ch.get('email', '?')}")
                    elif ch_type == "slack_user":
                        channel_summary.append("slack:user")
                    elif ch_type == "slack_channel":
                        channel_summary.append("slack:channel")

            # Build description with auto-verify note and environment
            env_label = f" [{environment_id}]" if environment_id else ""
            description = f"Created approver '{display_name}' ({approver_id}){env_label}"
            if auto_verified:
                description += " [auto-verified via promotion wizard]"

            details = {
                "approver_id": approver_id,
                "display_name": display_name,
                "channels": channel_summary,
            }
            if environment_id:
                details["environment"] = environment_id
            if auto_verified:
                details["auto_verified"] = True
                details["verification_method"] = "admin_promotion_wizard"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.APPROVER_CREATED,
                description=description,
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log approver created activity: {e}", exc_info=True)

    def log_approver_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        approver_id: str,
        display_name: str,
        changes: dict[str, Any] | None = None,
        ip_address: str | None = None,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver update event."""
        try:
            details: dict[str, Any] = {
                "approver_id": approver_id,
                "display_name": display_name,
            }
            if environment_id:
                details["environment"] = environment_id
            if changes:
                details["changes"] = changes

            # Build descriptive message based on changes
            description = self._build_approver_update_description(display_name, approver_id, changes)

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.APPROVER_UPDATED,
                description=description,
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log approver updated activity: {e}", exc_info=True)

    def _build_approver_update_description(
        self, display_name: str, approver_id: str, changes: dict[str, Any] | None
    ) -> str:
        """Build a descriptive message for approver update based on changes."""
        if not changes:
            return f"Updated approver '{display_name}'"

        parts: list[str] = []

        # Primary channel change
        if "primary_channel" in changes:
            primary = changes["primary_channel"]
            from_ch = primary.get("from", "(none)")
            to_ch = primary.get("to", "(none)")
            parts.append(f"changed primary channel from {from_ch} to {to_ch}")

        # Display name change
        if "display_name" in changes:
            name_change = changes["display_name"]
            parts.append(f"renamed from '{name_change.get('from')}' to '{name_change.get('to')}'")

        # Channels added
        if "channels_added" in changes:
            added = changes["channels_added"]
            if len(added) == 1:
                parts.append(f"added channel {added[0]}")
            else:
                parts.append(f"added {len(added)} channels")

        # Channels removed
        if "channels_removed" in changes:
            removed = changes["channels_removed"]
            if len(removed) == 1:
                parts.append(f"removed channel {removed[0]}")
            else:
                parts.append(f"removed {len(removed)} channels")

        if parts:
            return f"Updated approver '{display_name}': {', '.join(parts)}"

        return f"Updated approver '{display_name}'"

    def log_approver_verification_sent(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        approver_id: str,
        display_name: str,
        channels_count: int = 0,
        ip_address: str | None = None,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver verification sent event."""
        try:
            details: dict[str, Any] = {
                "approver_id": approver_id,
                "display_name": display_name,
                "channels_count": channels_count,
            }
            if environment_id:
                details["environment"] = environment_id
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.APPROVER_VERIFICATION_SENT,
                description=f"Sent verification to approver '{display_name}' ({channels_count} channel(s))",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log approver verification sent activity: {e}", exc_info=True)

    def log_approver_verified(
        self,
        company_id: str,
        approver_id: str,
        display_name: str,
        channel_type: str | None = None,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver verified event (called when all channels verified)."""
        try:
            details: dict[str, Any] = {
                "approver_id": approver_id,
                "display_name": display_name,
                "verified_channel": channel_type,
            }
            if environment_id:
                details["environment"] = environment_id
            self.repository.log_activity(
                company_id=company_id,
                user_id="system",
                user_email="system@lassare.com",
                event_type=ActivityEventType.APPROVER_VERIFIED,
                description=f"Approver '{display_name}' ({approver_id}) completed verification",
                details=details,
            )
        except Exception as e:
            logger.error(f"Failed to log approver verified activity: {e}", exc_info=True)

    def log_approver_verification_revoked(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        approver_id: str,
        display_name: str,
        approver_email: str | None = None,
        ip_address: str | None = None,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver verification revoked event."""
        try:
            details: dict[str, Any] = {
                "approver_id": approver_id,
                "display_name": display_name,
                "revoked_by": user_email,
            }
            if approver_email:
                details["approver_email"] = approver_email
            if environment_id:
                details["environment"] = environment_id

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.APPROVER_VERIFICATION_REVOKED,
                description=f"Revoked verification for approver '{display_name}' ({approver_id})",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log approver verification revoked activity: {e}", exc_info=True)

    def log_approver_removed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        approver_id: str,
        display_name: str,
        reason: str | None = None,
        ip_address: str | None = None,
        environment_id: str | None = None,
    ) -> None:
        """Log an approver removal event."""
        try:
            details: dict[str, Any] = {
                "approver_id": approver_id,
                "display_name": display_name,
            }
            if reason:
                details["reason"] = reason
            if environment_id:
                details["environment"] = environment_id

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.APPROVER_REMOVED,
                description=f"Removed approver '{display_name}' ({approver_id})",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log approver removed activity: {e}", exc_info=True)

    # =========================================================================
    # Policy Events
    # =========================================================================

    def log_policy_created(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        policy_id: str,
        display_name: str,
        approvers: list[str] | None = None,
        is_default: bool = False,
        ip_address: str | None = None,
        environment: str | None = None,
        project_name: str | None = None,
    ) -> None:
        """Log a policy creation event."""
        try:
            details: dict[str, Any] = {
                "policy_id": policy_id,
                "display_name": display_name,
                "is_default": is_default,
            }
            if approvers:
                details["approvers"] = approvers
            if environment:
                details["environment"] = environment
            if project_name:
                details["project_name"] = project_name

            # Build description with environment context
            env_suffix = f" [{environment}]" if environment else ""
            default_suffix = " [default]" if is_default else ""
            description = f"Created policy '{display_name}' ({policy_id}){env_suffix}{default_suffix}"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.POLICY_CREATED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log policy created activity: {e}", exc_info=True)

    def log_policy_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        policy_id: str,
        display_name: str,
        changes: dict[str, Any] | None = None,
        ip_address: str | None = None,
        environment: str | None = None,
        project_name: str | None = None,
    ) -> None:
        """Log a policy update event."""
        try:
            details: dict[str, Any] = {
                "policy_id": policy_id,
                "display_name": display_name,
            }
            if changes:
                details["changes"] = changes
            if environment:
                details["environment"] = environment
            if project_name:
                details["project_name"] = project_name

            # Build description with environment context
            env_suffix = f" [{environment}]" if environment else ""
            description = f"Updated policy '{display_name}' ({policy_id}){env_suffix}"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.POLICY_UPDATED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log policy updated activity: {e}", exc_info=True)

    def log_policy_deleted(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        project_id: str,
        policy_id: str,
        display_name: str,
        ip_address: str | None = None,
        environment: str | None = None,
        project_name: str | None = None,
    ) -> None:
        """Log a policy deletion event."""
        try:
            details: dict[str, Any] = {
                "policy_id": policy_id,
                "display_name": display_name,
            }
            if environment:
                details["environment"] = environment
            if project_name:
                details["project_name"] = project_name

            # Build description with environment context
            env_suffix = f" [{environment}]" if environment else ""
            description = f"Deleted policy '{display_name}' ({policy_id}){env_suffix}"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.POLICY_DELETED,
                description=description,
                details=details,
                project_id=project_id,
                project_name=project_name,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log policy deleted activity: {e}", exc_info=True)

    # =========================================================================
    # Verified Email Events
    # =========================================================================

    def log_verified_email_added(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        verified_email: str,
        verification_method: str = "link_click",
        approver_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log when an email is added to company verified emails list."""
        try:
            details: dict[str, Any] = {
                "verified_email": verified_email,
                "verification_method": verification_method,
            }
            if approver_id:
                details["approver_id"] = approver_id

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.VERIFIED_EMAIL_ADDED,
                description=f"Email '{verified_email}' added to verified emails",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log verified email added activity: {e}", exc_info=True)

    def log_verified_email_removed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        verified_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when an email is removed from company verified emails list."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.VERIFIED_EMAIL_REMOVED,
                description=f"Email '{verified_email}' removed from verified emails",
                details={
                    "verified_email": verified_email,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log verified email removed activity: {e}", exc_info=True)

    # =========================================================================
    # Email Domain Events
    # =========================================================================

    def log_email_domain_added(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        domain: str,
        from_prefix: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when a custom email domain is added."""
        try:
            from_address = f"{from_prefix}@{domain}"
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_ADDED,
                description=f"Added custom email domain '{domain}' ({from_address})",
                details={
                    "domain": domain,
                    "from_prefix": from_prefix,
                    "from_address": from_address,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain added activity: {e}", exc_info=True)

    def log_email_domain_verified(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        domain: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when a custom email domain is verified."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_VERIFIED,
                description=f"Verified custom email domain '{domain}'",
                details={"domain": domain},
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain verified activity: {e}", exc_info=True)

    def log_email_domain_updated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        domain: str,
        old_prefix: str,
        new_prefix: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when a custom email domain's from_prefix is changed."""
        try:
            old_address = f"{old_prefix}@{domain}"
            new_address = f"{new_prefix}@{domain}"
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_UPDATED,
                description=f"Changed email sender from '{old_address}' to '{new_address}'",
                details={
                    "domain": domain,
                    "old_prefix": old_prefix,
                    "new_prefix": new_prefix,
                    "old_address": old_address,
                    "new_address": new_address,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain updated activity: {e}", exc_info=True)

    def log_email_domain_default_set(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        domain: str,
        from_address: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when a custom email domain is set as default."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_DEFAULT_SET,
                description=f"Set '{domain}' as default email domain (sending from {from_address})",
                details={
                    "domain": domain,
                    "from_address": from_address,
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain default set activity: {e}", exc_info=True)

    def log_email_domain_default_cleared(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when default email domain is cleared (reverted to lassare.com)."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_DEFAULT_CLEARED,
                description="Reverted to default email domain (notifications@lassare.com)",
                details={
                    "from_address": "notifications@lassare.com",
                },
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain default cleared activity: {e}", exc_info=True)

    def log_email_domain_removed(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        domain: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when a custom email domain is removed."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.EMAIL_DOMAIN_REMOVED,
                description=f"Removed custom email domain '{domain}'",
                details={"domain": domain},
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log email domain removed activity: {e}", exc_info=True)

    # =========================================================================
    # Account Closure Events
    # =========================================================================

    def log_account_closure_initiated(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        effective_at: str,
        reason: str | None = None,
        feedback: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log when account closure is initiated."""
        try:
            details: dict[str, Any] = {
                "effective_at": effective_at,
            }
            if reason:
                details["reason"] = reason
            if feedback:
                details["feedback"] = feedback

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.ACCOUNT_CLOSURE_INITIATED,
                description=f"Account closure initiated by {user_email}",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log account closure initiated activity: {e}", exc_info=True)

    def log_account_closure_cancelled(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        ip_address: str | None = None,
    ) -> None:
        """Log when account closure is cancelled."""
        try:
            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.ACCOUNT_CLOSURE_CANCELLED,
                description=f"Account closure cancelled by {user_email}",
                details={},
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log account closure cancelled activity: {e}", exc_info=True)

    # =========================================================================
    # Teams Integration Events
    # =========================================================================

    def log_teams_connected(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        tenant_id: str,
        tenant_name: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log when Microsoft Teams workspace is connected."""
        try:
            details: dict[str, Any] = {
                "tenant_id": tenant_id,
            }
            if tenant_name:
                details["tenant_name"] = tenant_name

            description = "Connected Microsoft Teams"
            if tenant_name:
                description = f"Connected Microsoft Teams '{tenant_name}'"

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAMS_CONNECTED,
                description=description,
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log Teams connected activity: {e}", exc_info=True)

    def log_teams_disconnected(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        tenant_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        """Log when Microsoft Teams workspace is disconnected."""
        try:
            details: dict[str, Any] = {}
            if tenant_id:
                details["tenant_id"] = tenant_id

            self.repository.log_activity(
                company_id=company_id,
                user_id=user_id,
                user_email=user_email,
                event_type=ActivityEventType.TEAMS_DISCONNECTED,
                description="Disconnected Microsoft Teams",
                details=details,
                ip_address=ip_address,
            )
        except Exception as e:
            logger.error(f"Failed to log Teams disconnected activity: {e}", exc_info=True)


# Singleton instance for easy import
activity_service = ActivityService()
