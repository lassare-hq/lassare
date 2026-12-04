"""
Environment Access Control Middleware

Validates that users have proper environment access before modifying
approvers, webhooks, and other environment-scoped resources.

Key Rules:
- Global resources (environment_id=null) require production access to modify
- Staging-only users can only modify staging-scoped resources
- Production users can modify any resource
- Admins bypass environment checks (have full access)

"""

import logging
from typing import Any

from portal.backend.src.utils.exceptions import InsufficientPermissionsError

logger = logging.getLogger(__name__)


class EnvironmentAccessDenied(InsufficientPermissionsError):
    """Raised when user lacks environment access for the requested operation."""

    def __init__(self, message: str, resource_env: str | None = None, user_envs: list[str] | None = None):
        super().__init__(message=message, required_role=f"environment:{resource_env or 'global'}")
        self.resource_env = resource_env
        self.user_envs = user_envs or []


def validate_resource_access(
    user: dict[str, Any],
    resource_env: str | None,
    action: str = "modify",
) -> None:
    """
    Validate user can access a resource based on its environment.

    This is the core access control function for Phase 46 environment-scoped resources.

    Args:
        user: Current user dict from JWT (must have 'role' and 'environment_access')
        resource_env: Resource's environment_id (None = global, "staging", or "production")
        action: Action being performed ("create", "update", "delete", "read")

    Raises:
        EnvironmentAccessDenied: If user lacks access to perform the action

    Examples:
        >>> # Staging user trying to modify a global resource
        >>> validate_resource_access({"role": "developer", "environment_access": ["staging"]}, None, "update")
        EnvironmentAccessDenied: Modifying global resources requires production access

        >>> # Production user can modify any resource
        >>> validate_resource_access({"role": "developer", "environment_access": ["staging", "production"]}, "staging", "delete")
        # OK - no exception

        >>> # Admin bypasses all checks
        >>> validate_resource_access({"role": "admin"}, None, "delete")
        # OK - no exception
    """
    user_role = user.get("role", "")
    user_envs = user.get("environment_access", [])

    # Admins have full access
    if user_role == "admin":
        logger.debug("Admin user has full environment access")
        return

    # Read operations are generally allowed
    if action == "read":
        return

    # Global resources (env=null) require production access to modify
    # This is because changes to global resources affect production
    if resource_env is None:
        if "production" not in user_envs:
            logger.warning(
                f"User attempted to {action} global resource without production access",
                extra={
                    "user_id": user.get("user_id"),
                    "user_envs": user_envs,
                    "action": action,
                },
            )
            raise EnvironmentAccessDenied(
                message="Modifying global resources (available in all environments) requires production access. "
                "Contact your admin to request production environment access.",
                resource_env=None,
                user_envs=user_envs,
            )
        return

    # Environment-specific resources require matching access
    if resource_env not in user_envs:
        logger.warning(
            f"User attempted to {action} resource in {resource_env} environment without access",
            extra={
                "user_id": user.get("user_id"),
                "user_envs": user_envs,
                "resource_env": resource_env,
                "action": action,
            },
        )
        raise EnvironmentAccessDenied(
            message=f"You don't have access to {resource_env} environment. "
            f"Contact your admin to request access.",
            resource_env=resource_env,
            user_envs=user_envs,
        )


def validate_environment_id_for_create(
    user: dict[str, Any],
    requested_env: str | None,
) -> str | None:
    """
    Validate the environment_id a user can set when creating a resource.

    Returns the validated environment_id or raises an exception if not allowed.

    Args:
        user: Current user dict from JWT
        requested_env: Requested environment_id for the new resource

    Returns:
        The validated environment_id

    Raises:
        EnvironmentAccessDenied: If user cannot create resources in requested environment
    """
    user_role = user.get("role", "")
    user_envs = user.get("environment_access", [])

    # Admins can create in any environment
    if user_role == "admin":
        return requested_env

    # If requesting global (null), must have production access
    if requested_env is None:
        if "production" not in user_envs:
            raise EnvironmentAccessDenied(
                message="Creating global resources requires production access. "
                "Either select a specific environment or contact your admin for production access.",
                resource_env=None,
                user_envs=user_envs,
            )
        return requested_env

    # If requesting specific environment, must have access to it
    if requested_env not in user_envs:
        raise EnvironmentAccessDenied(
            message=f"You don't have access to create resources in {requested_env} environment.",
            resource_env=requested_env,
            user_envs=user_envs,
        )

    return requested_env


def get_allowed_environments(user: dict[str, Any]) -> list[str | None]:
    """
    Get list of environments user can create resources in.

    Returns a list of allowed environment_id values. None means "global" (all environments).

    Args:
        user: Current user dict from JWT

    Returns:
        List of allowed environment values (None, "staging", "production")
    """
    user_role = user.get("role", "")
    user_envs = user.get("environment_access", [])

    # Admins can use any environment
    if user_role == "admin":
        return [None, "staging", "production"]

    allowed = []

    # Can create in environments they have access to
    if "staging" in user_envs:
        allowed.append("staging")
    if "production" in user_envs:
        allowed.append("production")
        # Production access also allows global (null) resources
        allowed.append(None)

    return allowed


def can_modify_global_resource(user: dict[str, Any]) -> bool:
    """
    Check if user can modify global (environment_id=null) resources.

    Global resources affect production, so require production access.

    Args:
        user: Current user dict from JWT

    Returns:
        True if user can modify global resources
    """
    if user.get("role") == "admin":
        return True
    return "production" in user.get("environment_access", [])


def validate_system_approver_access(
    user: dict[str, Any],
    webhook_environment_id: str | None,
    action: str = "modify",
) -> None:
    """
    Validate access to a system approver based on its webhook's environment.

    System approvers inherit their environment from the linked webhook.
    This function checks if the user can access the webhook's environment.

    Args:
        user: Current user dict from JWT
        webhook_environment_id: Environment ID of the system approver's webhook
        action: Action being performed

    Raises:
        EnvironmentAccessDenied: If user lacks access
    """
    # System approvers inherit environment from their webhook
    validate_resource_access(user, webhook_environment_id, action)


def get_approver_environment(
    approver: dict[str, Any],
    webhook_environment_id: str | None = None,
) -> str | None:
    """
    Get the effective environment for an approver.

    For Person approvers: Returns the approver's own environment_id
    For System approvers: Returns the webhook's environment_id (passed as parameter)

    Args:
        approver: Approver dict or object (must have 'approver_type' and optionally 'environment_id')
        webhook_environment_id: Environment ID of the linked webhook (for system approvers)

    Returns:
        Effective environment ID (None, "staging", or "production")
    """
    approver_type = approver.get("approverType") or approver.get("approver_type", "person")

    if approver_type == "system":
        # System approvers inherit from webhook
        return webhook_environment_id
    else:
        # Person approvers have their own environment
        return approver.get("environmentId") or approver.get("environment_id")


def can_assign_approver_to_policy(
    approver_env: str | None,
    policy_env: str,
) -> bool:
    """
    Check if an approver is compatible with a policy's environment.

    Compatibility rules:
    - Global approvers (env=null) are compatible with all policies
    - Staging approvers only compatible with staging policies
    - Production approvers only compatible with production policies

    Args:
        approver_env: Approver's effective environment (from get_approver_environment)
        policy_env: Policy's environment ("staging" or "production")

    Returns:
        True if approver can be assigned to the policy
    """
    # Global approvers work in all environments
    if approver_env is None:
        return True

    # Environment-specific approvers must match
    return approver_env == policy_env


def filter_compatible_approvers(
    approvers: list[dict[str, Any]],
    policy_env: str,
    webhook_lookup: dict[str, str | None] | None = None,
) -> list[dict[str, Any]]:
    """
    Filter a list of approvers to only those compatible with a policy's environment.

    Args:
        approvers: List of approver dicts
        policy_env: Target policy's environment
        webhook_lookup: Dict mapping webhook_id -> environment_id (for system approvers)

    Returns:
        List of compatible approvers
    """
    webhook_lookup = webhook_lookup or {}
    compatible = []

    for approver in approvers:
        approver_type = approver.get("approverType") or approver.get("approver_type", "person")

        if approver_type == "system":
            webhook_id = approver.get("webhookId") or approver.get("webhook_id")
            approver_env = webhook_lookup.get(webhook_id)
        else:
            approver_env = approver.get("environmentId") or approver.get("environment_id")

        if can_assign_approver_to_policy(approver_env, policy_env):
            compatible.append(approver)

    return compatible
