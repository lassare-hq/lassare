"""
Role-Based Access Control (RBAC) Middleware

Authorization checks for admin vs developer roles.

Key Features:
- Role-based permission checks
- Environment-scoped access control
- Admin-only operation enforcement
"""

import logging

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)


class RBACMiddleware:
    """
    RBAC middleware for role and environment-based access control.

    Roles:
    - admin: Full access to all resources and operations (team, settings, projects)
    - developer: Project config, API access, no team management
    - coder: Ask tool and personal API key only, read-only Portal access (for AI coding assistants)
    - member: Deprecated alias for coder (kept for backwards compatibility)

    Environment Access:
    - Users can only access projects/resources in their allowed environments
    - Admins bypass environment restrictions (full access)
    - Coders have no environment access (only Agent Setup page)
    """

    @staticmethod
    def require_admin(user: dict) -> None:
        """
        Require admin role for operation.

        Args:
            user: Current user dict with role field

        Raises:
            HTTPException 403: User is not admin
        """
        if user.get("role") != "admin":
            logger.warning(
                "Access denied: Admin role required",
                extra={
                    "user_id": user.get("user_id"),
                    "user_role": user.get("role"),
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "permission_denied",
                    "message": "This operation requires admin role",
                    "details": "Only admins can perform this action. Contact your team admin for assistance.",
                    "documentationUrl": "https://docs.lassare.com/team/roles",
                },
            )

    @staticmethod
    def require_developer_or_admin(user: dict) -> None:
        """
        Require at least developer role (blocks coder from config endpoints).

        Coders can only use MCP ask tool and create personal API keys.

        Args:
            user: Current user dict with role field

        Raises:
            HTTPException 403: User is coder (limited access)
        """
        role = user.get("role")
        if role in ("coder", "member"):  # member is deprecated alias for coder
            logger.warning(
                "Access denied: Coder role restricted to Agent Setup",
                extra={
                    "user_id": user.get("user_id"),
                    "user_role": role,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "coder_restricted",
                    "message": "Your role only has access to Agent Setup",
                    "details": "Coders can use the ask tool and create personal API keys. Contact your admin to upgrade your role.",
                    "redirectUrl": "/developer-setup",
                    "documentationUrl": "https://docs.lassare.com/team/roles",
                },
            )

    @staticmethod
    def require_api_access(user: dict) -> None:
        """
        Require API access (admin or developer role).

        Coders cannot use the REST API, only MCP ask tool.

        Args:
            user: Current user dict with role field

        Raises:
            HTTPException 403: User is coder (no API access)
        """
        role = user.get("role")
        if role in ("coder", "member"):  # member is deprecated alias for coder
            logger.warning(
                "Access denied: Coder role has no API access",
                extra={
                    "user_id": user.get("user_id"),
                    "user_role": role,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "api_access_denied",
                    "message": "Your role does not have API access",
                    "details": "Coders can only use the ask tool. Contact your admin for API access.",
                    "documentationUrl": "https://docs.lassare.com/team/roles",
                },
            )

    @staticmethod
    def require_environment_access(user: dict, environment_id: str) -> None:
        """
        Check if user has access to specified environment.

        Admins bypass this check (full access).
        Developers must have environment in their environment_access list.

        Args:
            user: Current user dict
            environment_id: Environment to check access for

        Raises:
            HTTPException 403: User lacks environment access
        """
        # Admins have full access to all environments
        if user.get("role") == "admin":
            return

        # Developers must have environment in their access list
        environment_access = user.get("environment_access", [])
        if environment_id not in environment_access:
            logger.warning(
                f"Access denied: User lacks access to environment {environment_id}",
                extra={
                    "user_id": user.get("user_id"),
                    "environment_id": environment_id,
                    "user_access": environment_access,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "environment_access_denied",
                    "message": f"You don't have access to the {environment_id} environment",
                    "details": f"Your access is limited to: {', '.join(environment_access)}. Contact your admin to request access.",
                    "documentationUrl": "https://docs.lassare.com/team/environments",
                },
            )

    @staticmethod
    def filter_by_environment_access(user: dict, items: list[dict], env_field: str = "environment_id") -> list[dict]:
        """
        Filter list of items to only those user has environment access to.

        Admins see all items.
        Developers only see items in their environment_access list.

        Args:
            user: Current user dict
            items: List of items to filter (each must have env_field)
            env_field: Field name containing environment_id

        Returns:
            Filtered list of items
        """
        # Admins see everything
        if user.get("role") == "admin":
            return items

        # Developers only see their environments
        environment_access = user.get("environment_access", [])
        filtered = [item for item in items if item.get(env_field) in environment_access]

        logger.debug(
            f"Filtered {len(items)} items to {len(filtered)} based on environment access",
            extra={
                "user_id": user.get("user_id"),
                "total_items": len(items),
                "filtered_items": len(filtered),
            },
        )

        return filtered

    @staticmethod
    def can_modify_resource(user: dict, resource_owner_id: str) -> bool:
        """
        Check if user can modify a resource.

        Rules:
        - Admins can modify any resource
        - Developers can only modify their own resources

        Args:
            user: Current user dict
            resource_owner_id: User ID who owns the resource

        Returns:
            True if user can modify, False otherwise
        """
        # Admins can modify anything
        if user.get("role") == "admin":
            return True

        # Developers can only modify their own resources
        return user.get("user_id") == resource_owner_id


# Convenience functions for FastAPI dependency injection


async def require_admin_role(user: dict) -> dict:
    """
    FastAPI dependency to require admin role.

    Usage:
        @router.post("/admin-only", dependencies=[Depends(require_admin_role)])
        async def admin_operation():
            ...

    Args:
        user: Current user from JWT

    Returns:
        User dict if admin

    Raises:
        HTTPException 403: User is not admin
    """
    RBACMiddleware.require_admin(user)
    return user


def require_environment(environment_id: str):
    """
    FastAPI dependency factory to require environment access.

    Usage:
        @router.get("/projects/{id}")
        async def get_project(
            id: str,
            user: dict = Depends(get_current_user),
            _: None = Depends(require_environment("production"))
        ):
            ...

    Args:
        environment_id: Environment to check

    Returns:
        Dependency function
    """

    async def check_environment_access(user: dict) -> None:
        RBACMiddleware.require_environment_access(user, environment_id)

    return check_environment_access
