"""
Admin Role-Based Access Control (RBAC) Middleware

Admin RBAC with viewer, operator, superadmin roles.

Role hierarchy and permissions:

1. **viewer** (read-only):
   - View companies and details
   - View DLQ entries
   - View activity logs
   - View audit logs
   - CANNOT: modify data, suspend accounts, adjust limits

2. **operator** (operational admin):
   - All viewer permissions
   - Retry DLQ entries
   - Purge DLQ entries
   - Suspend/unsuspend companies
   - Adjust company limits
   - Reset circuit breakers
   - CANNOT: manage admin users, change permissions

3. **superadmin** (full admin):
   - All operator permissions
   - Manage admin users (create, delete, change roles)
   - Configure system-wide settings
   - Access audit trail of all actions
   - Override any permission check

Role assignment:
- Roles are managed via Cognito User Pool Groups
- Admin users are added to groups: "viewer", "operator", "superadmin"
- JWT token includes roles in cognito:groups claim
- RBAC middleware checks token roles before allowing operations
"""

from collections.abc import Callable

from aws_lambda_powertools import Logger
from fastapi import Depends, HTTPException, status
from portal.backend.src.api.middleware.admin_auth import get_admin_user

logger = Logger(service="admin-rbac")


# ============================================================================
# Role Definitions and Permissions
# ============================================================================


# Role hierarchy (higher index = more permissions)
ROLE_HIERARCHY = ["viewer", "operator", "superadmin"]

# Permission matrix: operation -> minimum required role
PERMISSIONS = {
    # Company operations
    "companies:list": "viewer",
    "companies:view": "viewer",
    "companies:suspend": "operator",
    "companies:unsuspend": "operator",
    "companies:adjust_limits": "operator",
    # Webhook DLQ operations
    "dlq:list": "viewer",
    "dlq:retry": "operator",
    "dlq:purge": "operator",
    # Circuit breaker operations
    "circuit_breaker:reset": "operator",
    # Log operations
    "logs:view_company_activity": "viewer",
    "logs:view_audit": "viewer",
    # Admin management (superadmin only)
    "admin:manage_users": "superadmin",
    "admin:manage_roles": "superadmin",
    "admin:system_config": "superadmin",
}


def get_role_level(role: str) -> int:
    """
    Get numeric level for role.

    Args:
        role: Role name (viewer, operator, superadmin)

    Returns:
        Numeric level (0 = viewer, 1 = operator, 2 = superadmin)

    Raises:
        ValueError: If role is invalid
    """
    try:
        return ROLE_HIERARCHY.index(role)
    except ValueError:
        raise ValueError(f"Invalid role: {role}")


def has_permission(user_roles: list[str], required_role: str) -> bool:
    """
    Check if user has required role or higher.

    Role hierarchy: superadmin > operator > viewer

    Args:
        user_roles: List of roles assigned to user (from JWT cognito:groups)
        required_role: Minimum required role for operation

    Returns:
        True if user has sufficient permissions

    Example:
        has_permission(["operator"], "viewer") -> True (operator > viewer)
        has_permission(["viewer"], "operator") -> False (viewer < operator)
        has_permission(["superadmin"], "operator") -> True (superadmin > operator)
        has_permission(["operator", "viewer"], "viewer") -> True (has at least one sufficient role)
    """
    if not user_roles:
        return False

    try:
        required_level = get_role_level(required_role)

        # Check if user has ANY role at or above required level
        for role in user_roles:
            try:
                user_level = get_role_level(role)
                if user_level >= required_level:
                    return True
            except ValueError:
                # Skip invalid roles
                logger.warning(f"User has invalid role: {role}")
                continue

        return False

    except ValueError:
        logger.error(f"Invalid required role: {required_role}")
        return False


def require_admin_role(allowed_roles: list[str]) -> Callable:
    """
    FastAPI dependency for role-based access control.

    Args:
        allowed_roles: List of roles that can access this endpoint

    Returns:
        FastAPI dependency function that returns admin_user dict after checking roles

    Raises:
        HTTPException 403: If user doesn't have required role

    Usage:
        @router.post("/companies/{id}/suspend")
        async def suspend_company(
            company_id: str,
            admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
        ):
            # Only operators and superadmins can access this endpoint
            # admin_user is returned from the dependency after role check
            ...
    """

    async def check_role(admin_user: dict = Depends(get_admin_user)) -> dict:
        """
        Verify admin user has one of the allowed roles.

        Args:
            admin_user: Admin user dict from get_admin_user dependency

        Raises:
            HTTPException 403: If insufficient permissions
        """
        user_roles = admin_user.get("roles", [])
        user_email = admin_user.get("email", "unknown")

        # Check if user has ANY of the allowed roles (at or above minimum level)
        min_role = min(allowed_roles, key=get_role_level)

        if not has_permission(user_roles, min_role):
            logger.warning(
                f"Admin {user_email} denied access: insufficient permissions",
                extra={
                    "admin_email": user_email,
                    "user_roles": user_roles,
                    "required_roles": allowed_roles,
                },
            )

            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {min_role} or higher. Your roles: {', '.join(user_roles) or 'none'}",
            )

        logger.debug(
            f"Admin {user_email} authorized with role {user_roles}",
            extra={
                "admin_email": user_email,
                "user_roles": user_roles,
                "required_roles": allowed_roles,
            },
        )

        # Return admin_user so endpoint can use it
        return admin_user

    return check_role


def require_permission(permission: str) -> Callable:
    """
    FastAPI dependency for permission-based access control.

    Alternative to require_admin_role that uses permission strings.

    Args:
        permission: Permission string (e.g., "companies:suspend", "dlq:retry")

    Returns:
        FastAPI dependency function that returns admin_user dict after checking permission

    Raises:
        HTTPException 403: If user doesn't have required permission

    Usage:
        @router.post("/companies/{id}/suspend")
        async def suspend_company(
            company_id: str,
            admin_user: Annotated[dict, Depends(require_permission("companies:suspend"))],
        ):
            # Only admins with companies:suspend permission can access
            # admin_user is returned from the dependency after permission check
            ...
    """

    async def check_permission(admin_user: dict = Depends(get_admin_user)) -> dict:
        """
        Verify admin user has required permission.

        Args:
            admin_user: Admin user dict from get_admin_user dependency

        Raises:
            HTTPException 403: If insufficient permissions
            HTTPException 500: If permission is not defined
        """
        user_roles = admin_user.get("roles", [])
        user_email = admin_user.get("email", "unknown")

        # Look up minimum required role for this permission
        required_role = PERMISSIONS.get(permission)

        if not required_role:
            logger.error(
                f"Unknown permission: {permission}",
                extra={"permission": permission},
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Unknown permission: {permission}",
            )

        # Check if user has required role or higher
        if not has_permission(user_roles, required_role):
            logger.warning(
                f"Admin {user_email} denied access: missing permission {permission}",
                extra={
                    "admin_email": user_email,
                    "user_roles": user_roles,
                    "required_permission": permission,
                    "required_role": required_role,
                },
            )

            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required: {permission} (minimum role: {required_role}). Your roles: {', '.join(user_roles) or 'none'}",
            )

        logger.debug(
            f"Admin {user_email} authorized for permission {permission}",
            extra={
                "admin_email": user_email,
                "user_roles": user_roles,
                "permission": permission,
            },
        )

        # Return admin_user so endpoint can use it
        return admin_user

    return check_permission


# ============================================================================
# Role Management Functions
# ============================================================================


def validate_role_assignment(
    admin_user_roles: list[str],
    target_role: str,
) -> None:
    """
    Validate that admin can assign/remove roles.

    Rule: Admin can only assign roles at or below their highest role.

    Args:
        admin_user_roles: Roles of admin performing action
        target_role: Role being assigned/removed

    Raises:
        HTTPException 403: If admin cannot manage this role
        ValueError: If target role is invalid

    Example:
        validate_role_assignment(["operator"], "viewer")  -> OK
        validate_role_assignment(["operator"], "superadmin")  -> Error
        validate_role_assignment(["superadmin"], "operator")  -> OK
    """
    if not admin_user_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No roles assigned - cannot manage roles",
        )

    try:
        target_level = get_role_level(target_role)
        max_admin_level = max(get_role_level(role) for role in admin_user_roles)

        if target_level > max_admin_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Cannot assign role '{target_role}' - you can only assign roles at or below your highest role",
            )

    except ValueError as e:
        raise ValueError(f"Invalid role: {e}")


def get_assignable_roles(admin_user_roles: list[str]) -> list[str]:
    """
    Get list of roles that admin can assign.

    Args:
        admin_user_roles: Roles of admin user

    Returns:
        List of roles that can be assigned (at or below admin's highest role)

    Example:
        get_assignable_roles(["operator"]) -> ["viewer", "operator"]
        get_assignable_roles(["superadmin"]) -> ["viewer", "operator", "superadmin"]
        get_assignable_roles(["viewer"]) -> ["viewer"]
    """
    if not admin_user_roles:
        return []

    try:
        max_admin_level = max(get_role_level(role) for role in admin_user_roles)
        return ROLE_HIERARCHY[: max_admin_level + 1]
    except ValueError:
        return []


# ============================================================================
# Audit Logging for RBAC Events
# ============================================================================


def log_rbac_event(
    admin_user_id: str,
    admin_email: str,
    event_type: str,
    target_user_id: str | None = None,
    target_role: str | None = None,
    success: bool = True,
    reason: str | None = None,
) -> None:
    """
    Log RBAC-related events for audit trail.

    Args:
        admin_user_id: Admin performing action
        admin_email: Admin email address
        event_type: Event type (role_assigned, role_removed, access_denied, etc.)
        target_user_id: Target admin user (for role changes)
        target_role: Role being assigned/removed
        success: Whether operation succeeded
        reason: Reason for action (for failures)
    """
    logger.info(
        f"RBAC event: {event_type}",
        extra={
            "event_type": event_type,
            "admin_user_id": admin_user_id,
            "admin_email": admin_email,
            "target_user_id": target_user_id,
            "target_role": target_role,
            "success": success,
            "reason": reason,
        },
    )

    # TODO: Also write to DynamoDB audit log via AdminActionRepository


# ============================================================================
# Testing and Development Helpers
# ============================================================================


def simulate_admin_user(
    email: str = "admin@lassare.com",
    roles: list[str] | None = None,
) -> dict:
    """
    Create simulated admin user for testing.

    WARNING: Only use in unit tests, NOT in production.

    Args:
        email: Admin email address
        roles: List of roles (default: ["superadmin"])

    Returns:
        Admin user dict matching format from get_admin_user

    Usage:
        admin_user = simulate_admin_user("test@lassare.com", ["operator"])
        # Use in tests to mock authenticated admin
    """
    import uuid

    if roles is None:
        roles = ["superadmin"]

    return {
        "user_id": str(uuid.uuid4()),
        "email": email,
        "username": email,
        "roles": roles,
        "auth_time": 0,
        "token_payload": {},
    }


# ============================================================================
# Role Configuration
# ============================================================================


def get_role_description(role: str) -> str:
    """
    Get human-readable role description.

    Args:
        role: Role name

    Returns:
        Description of role permissions

    Example:
        get_role_description("operator")
        -> "Can view data and perform operational tasks (suspend accounts, retry webhooks)"
    """
    descriptions = {
        "viewer": "Read-only access to companies, webhooks, and logs. Cannot modify any data.",
        "operator": "Can view data and perform operational tasks (suspend accounts, adjust limits, retry webhooks). Cannot manage admin users.",
        "superadmin": "Full administrative access including user management, role assignments, and system configuration.",
    }

    return descriptions.get(role, "Unknown role")


def get_all_permissions() -> dict[str, str]:
    """
    Get all defined permissions and their required roles.

    Returns:
        Dict mapping permission -> required role

    Usage:
        permissions = get_all_permissions()
        for perm, role in permissions.items():
            print(f"{perm}: requires {role}")
    """
    return PERMISSIONS.copy()
