"""
Role Service

Role checking and permission utilities for RBAC.
"""

import logging
from typing import Any

from portal.backend.src.models.user import User, UserRole

logger = logging.getLogger(__name__)


class RoleService:
    """
    Service for role-based access control.

    Provides methods to:
    - Check role permissions
    - Determine feature access by role
    - Validate role assignments
    """

    # Role hierarchy: higher index = more permissions
    ROLE_HIERARCHY = {
        UserRole.CODER: 0,  # MCP-only role for AI coding assistants
        UserRole.MEMBER: 0,  # Deprecated: alias for CODER
        UserRole.DEVELOPER: 1,
        UserRole.ADMIN: 2,
    }

    # Resource access by role
    RESOURCE_ACCESS = {
        "team": [UserRole.ADMIN],
        "settings": [UserRole.ADMIN],
        "projects": [UserRole.ADMIN, UserRole.DEVELOPER],
        "api_keys": [UserRole.ADMIN, UserRole.DEVELOPER],
        "approvers": [UserRole.ADMIN, UserRole.DEVELOPER],
        "webhooks": [UserRole.ADMIN, UserRole.DEVELOPER],
        "mcp": [UserRole.ADMIN, UserRole.DEVELOPER, UserRole.CODER, UserRole.MEMBER],
        "approvals": [UserRole.ADMIN, UserRole.DEVELOPER, UserRole.CODER, UserRole.MEMBER],
    }

    @staticmethod
    def has_permission(user: User, resource: str) -> bool:
        """
        Check if user has permission to access a resource.

        Args:
            user: User instance
            resource: Resource name (e.g., team, projects, mcp)

        Returns:
            True if user has permission
        """
        allowed_roles = RoleService.RESOURCE_ACCESS.get(resource, [])
        return user.role in allowed_roles

    @staticmethod
    def has_minimum_role(user: User, minimum_role: UserRole) -> bool:
        """
        Check if user has at least the specified role level.

        Args:
            user: User instance
            minimum_role: Minimum required role

        Returns:
            True if user has sufficient role
        """
        user_level = RoleService.ROLE_HIERARCHY.get(user.role, 0)
        required_level = RoleService.ROLE_HIERARCHY.get(minimum_role, 0)
        return user_level >= required_level

    @staticmethod
    def can_manage_users(user: User) -> bool:
        """Check if user can manage team members."""
        return user.role == UserRole.ADMIN

    @staticmethod
    def can_manage_projects(user: User) -> bool:
        """Check if user can manage projects and configurations."""
        return user.role in (UserRole.ADMIN, UserRole.DEVELOPER)

    @staticmethod
    def can_use_api(user: User) -> bool:
        """Check if user can use the API (not MCP)."""
        return user.role in (UserRole.ADMIN, UserRole.DEVELOPER)

    @staticmethod
    def can_use_mcp(user: User) -> bool:
        """Check if user can use MCP (all roles can)."""
        return True  # All roles can use MCP

    @staticmethod
    def can_respond_to_approvals(user: User) -> bool:
        """Check if user can respond to approval requests."""
        return True  # All roles can respond to approvals

    @staticmethod
    def get_allowed_resources(user: User) -> list[str]:
        """
        Get list of resources user can access.

        Args:
            user: User instance

        Returns:
            List of resource names
        """
        return [
            resource
            for resource, roles in RoleService.RESOURCE_ACCESS.items()
            if user.role in roles
        ]

    @staticmethod
    def get_available_roles() -> list[dict[str, Any]]:
        """
        Get assignable roles.

        Returns:
            List of role options with descriptions
        """
        return [
            {
                "role": UserRole.ADMIN.value,
                "name": "Admin",
                "description": "Full access to team, settings, and projects",
            },
            {
                "role": UserRole.DEVELOPER.value,
                "name": "Developer",
                "description": "Can manage projects and use API, no team access",
            },
            {
                "role": UserRole.CODER.value,
                "name": "Coder",
                "description": "Ask tool access only - for AI coding assistants (vibe coding)",
            },
        ]

    @staticmethod
    def get_role_permissions(role: UserRole) -> dict[str, bool]:
        """
        Get permission flags for a role.

        Args:
            role: User role

        Returns:
            Dict with permission flags
        """
        # Coder and Member roles have same permissions (Member is deprecated alias)
        is_coder_or_member = role in (UserRole.CODER, UserRole.MEMBER)
        return {
            "can_manage_team": role == UserRole.ADMIN,
            "can_manage_settings": role == UserRole.ADMIN,
            "can_manage_projects": role in (UserRole.ADMIN, UserRole.DEVELOPER),
            "can_manage_api_keys": role in (UserRole.ADMIN, UserRole.DEVELOPER),
            "can_use_api": role in (UserRole.ADMIN, UserRole.DEVELOPER),
            "can_use_mcp": True,
            "can_respond_approvals": True,
            "portal_access": "full" if role == UserRole.ADMIN else ("projects" if role == UserRole.DEVELOPER else "readonly"),
        }
