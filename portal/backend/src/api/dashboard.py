"""
Dashboard API Endpoints

Provides aggregated dashboard statistics filtered by environment.

Endpoints:
- GET /dashboard/stats - Get dashboard statistics for selected environment

Authorization: Requires JWT auth
"""

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.repositories.api_key_repo import APIKeyRepository
from portal.backend.src.repositories.approver_repository import ApproverRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.gateway_request_repo import GatewayRequestRepository
from portal.backend.src.repositories.policy_repository import PolicyRepository
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.repositories.team_invitation_repository import TeamInvitationRepository
from portal.backend.src.repositories.webhook_repository import WebhookRepository
from portal.backend.src.utils.timezone import get_today_start_in_timezone
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

# Initialize repositories
project_repo = ProjectRepository()
company_repo = CompanyRepository()
gateway_request_repo = GatewayRequestRepository()
webhook_repo = WebhookRepository()
team_invitation_repo = TeamInvitationRepository()
approver_repo = ApproverRepository()
api_key_repo = APIKeyRepository()
policy_repo = PolicyRepository()


# ============================================================================
# Response Models
# ============================================================================


class ProjectSummary(BaseModel):
    """Summary stats for a single project."""

    model_config = {"populate_by_name": True}

    project_id: str = Field(..., alias="projectId")
    project_name: str = Field(..., alias="projectName")
    description: str | None = Field(None)
    environment_id: str = Field(..., alias="environmentId")
    requests_today: int = Field(..., alias="requestsToday")
    pending_count: int = Field(..., alias="pendingCount")
    last_activity: str | None = Field(None, alias="lastActivity")


class DashboardAlert(BaseModel):
    """Alert/warning for dashboard display."""

    model_config = {"populate_by_name": True}

    alert_type: str = Field(..., alias="alertType")  # warning, error, info
    message: str
    action_url: str | None = Field(None, alias="actionUrl")
    action_label: str | None = Field(None, alias="actionLabel")


class OnboardingStatus(BaseModel):
    """Onboarding progress for new users."""

    model_config = {"populate_by_name": True}

    environment: str = Field(..., description="Environment this onboarding status is for")
    has_project: bool = Field(..., alias="hasProject")
    has_approver: bool = Field(..., alias="hasApprover")
    has_policy: bool = Field(..., alias="hasPolicy")
    has_api_key: bool = Field(..., alias="hasApiKey")
    has_first_request: bool = Field(..., alias="hasFirstRequest")


class DashboardStatsResponse(BaseModel):
    """Dashboard statistics response."""

    model_config = {"populate_by_name": True}

    # Environment context
    environment: str = Field(..., description="Selected environment (staging/production)")
    available_environments: list[str] = Field(..., alias="availableEnvironments")

    # Quick stats
    pending_approvals: int = Field(..., alias="pendingApprovals")
    requests_today: int = Field(..., alias="requestsToday")
    approval_rate_7d: float = Field(..., alias="approvalRate7d")  # Percentage
    webhook_health: str = Field(..., alias="webhookHealth")  # ok, warning, error
    webhook_failures_24h: int = Field(..., alias="webhookFailures24h")

    # Admin-only stats (null for non-admin users)
    pending_team_invitations: int | None = Field(None, alias="pendingTeamInvitations")
    pending_approver_verifications: int | None = Field(None, alias="pendingApproverVerifications")

    # Projects in this environment
    projects: list[ProjectSummary] = Field(default_factory=list)

    # Alerts/warnings
    alerts: list[DashboardAlert] = Field(default_factory=list)

    # Onboarding progress (null when all steps complete)
    onboarding: OnboardingStatus | None = Field(None)


# ============================================================================
# GET /dashboard/stats - Get Dashboard Statistics
# ============================================================================


@router.get("/stats", response_model=DashboardStatsResponse)
async def get_dashboard_stats(
    environment: str | None = Query(
        None,
        alias="environment",
        description="Environment to filter by (staging/production). Defaults to user preference or first available.",
    ),
    current_user: dict = Depends(get_current_user),
) -> DashboardStatsResponse:
    """
    Get dashboard statistics for the selected environment.

    Stats are filtered by:
    - Environment (staging/production)
    - Projects the user has access to

    Returns:
    - Quick stats (pending approvals, requests today, approval rate, webhook health)
    - Project summaries with per-project stats
    - Alerts and warnings

    Args:
        environment: Environment to filter (defaults to user preference)
        current_user: Current authenticated user

    Returns:
        Dashboard statistics

    Raises:
        HTTPException 400: Invalid environment
        HTTPException 403: No access to requested environment
    """
    try:
        company_id = current_user["company_id"]
        user_role = current_user.get("role", "developer")
        user_env_access = current_user.get("environment_access", [])

        # Determine available environments for this user
        if user_role == "admin":
            available_environments = ["staging", "production"]
        else:
            available_environments = [e for e in user_env_access if e in ["staging", "production"]]

        if not available_environments:
            # No environment access - return empty stats
            return DashboardStatsResponse(
                environment="",
                availableEnvironments=[],
                pendingApprovals=0,
                requestsToday=0,
                approvalRate7d=0.0,
                webhookHealth="ok",
                webhookFailures24h=0,
                projects=[],
                alerts=[
                    DashboardAlert(
                        alertType="warning",
                        message="You don't have access to any environments. Contact your admin.",
                    )
                ],
            )

        # Validate and select environment
        if environment:
            if environment not in ["staging", "production"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid environment: {environment}. Must be staging or production.",
                )
            if environment not in available_environments:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"You don't have access to {environment} environment.",
                )
            selected_env = environment
        else:
            # Default: prefer production if available, else first available
            selected_env = "production" if "production" in available_environments else available_environments[0]

        # Get projects in selected environment
        projects = project_repo.list_by_environment(company_id, selected_env)
        project_ids = {p.project_id for p in projects}

        # Initialize counters
        total_pending = 0
        total_requests_today = 0
        total_approved_7d = 0
        total_rejected_7d = 0
        total_requests_fetched = 0
        project_summaries = []
        alerts = []

        # Get company timezone for "today" calculation
        company = company_repo.get_by_id(company_id)
        company_tz = company.timezone if company and company.timezone else "UTC"

        # Calculate time boundaries using company timezone
        now = datetime.now(UTC)
        today_start = get_today_start_in_timezone(company_tz)
        seven_days_ago = now - timedelta(days=7)

        # OPTIMIZATION: Query all company requests once (7 days), group by project_id
        # Instead of N queries (one per project), we do 1 query
        project_stats: dict[str, dict] = {
            pid: {"pending": 0, "today": 0, "approved_7d": 0, "rejected_7d": 0, "last_activity": None}
            for pid in project_ids
        }
        all_requests = []  # Shared with onboarding check to avoid duplicate query

        try:
            # Query all requests from last 7 days in one call
            all_requests, _ = gateway_request_repo.query_by_company(
                company_id=company_id,
                start_date=seven_days_ago,
                limit=500,  # Reasonable limit for dashboard
            )

            # Group stats by project_id
            for req in all_requests:
                # Skip if not in selected environment's projects
                if req.project_id not in project_ids:
                    continue

                stats = project_stats[req.project_id]
                req_created = datetime.fromisoformat(req.created_at.replace("Z", "+00:00"))

                # Pending count
                if req.status == "pending":
                    stats["pending"] += 1
                    total_pending += 1

                # Requests today
                if req_created >= today_start:
                    stats["today"] += 1
                    total_requests_today += 1

                # 7-day approval stats
                if req.status == "approved":
                    stats["approved_7d"] += 1
                    total_approved_7d += 1
                elif req.status == "rejected":
                    stats["rejected_7d"] += 1
                    total_rejected_7d += 1

                # Track last activity
                if stats["last_activity"] is None or req.created_at > stats["last_activity"]:
                    stats["last_activity"] = req.created_at

            total_requests_fetched = len(all_requests)

        except Exception as e:
            logger.warning(f"Failed to get request stats: {e}")

        # Build project summaries from aggregated stats
        for project in projects:
            stats = project_stats.get(project.project_id, {})
            project_summaries.append(
                ProjectSummary(
                    projectId=project.project_id,
                    projectName=project.project_name,
                    description=project.description,
                    environmentId=selected_env,
                    requestsToday=stats.get("today", 0),
                    pendingCount=stats.get("pending", 0),
                    lastActivity=stats.get("last_activity"),
                )
            )

        # Calculate approval rate
        total_decided_7d = total_approved_7d + total_rejected_7d
        approval_rate_7d = (total_approved_7d / total_decided_7d * 100) if total_decided_7d > 0 else 0.0

        # Get webhook health (aggregate from all webhooks in selected environment)
        # Only count LIVE failures (exclude test failures from health metrics)
        # OPTIMIZATION: Query all company webhooks once, filter by project_ids
        webhook_failures_24h = 0
        webhook_health = "ok"
        circuit_breakers_open = 0
        try:
            # Get all webhooks for company in one query (instead of N queries)
            all_webhooks = webhook_repo.list_by_company(company_id)
            for wh in all_webhooks:
                # Only count webhooks for projects in selected environment
                if wh.project_id not in project_ids:
                    continue
                if wh.circuit_breaker_open:
                    circuit_breakers_open += 1
                # Use live_failures only (ignore test failures)
                webhook_failures_24h += wh.live_failures

            # Determine health status
            if circuit_breakers_open > 0:
                webhook_health = "error"
            elif webhook_failures_24h > 0:
                webhook_health = "warning"
            else:
                webhook_health = "ok"
        except Exception as e:
            logger.warning(f"Failed to check webhook health: {e}")

        # Add webhook alert if there are issues
        if circuit_breakers_open > 0:
            alerts.append(
                DashboardAlert(
                    alertType="error",
                    message=f"{circuit_breakers_open} webhook{'s' if circuit_breakers_open > 1 else ''} with circuit breaker open",
                    actionUrl="/settings/webhooks",
                    actionLabel="View Webhooks",
                )
            )
        elif webhook_failures_24h > 0:
            alerts.append(
                DashboardAlert(
                    alertType="warning",
                    message=f"{webhook_failures_24h} webhook delivery failure{'s' if webhook_failures_24h > 1 else ''}",
                    actionUrl="/settings/webhooks",
                    actionLabel="View Webhooks",
                )
            )

        # Check for stale pending requests (> 4 hours)
        stale_pending = 0
        for project in project_summaries:
            if project.pending_count > 0:
                # Would need to check actual request timestamps
                # For now, just flag if there are pending requests
                pass

        if total_pending > 0:
            alerts.append(
                DashboardAlert(
                    alertType="info",
                    message=f"{total_pending} approval request{'s' if total_pending > 1 else ''} pending",
                    actionUrl=f"/requests?environment={selected_env}&status=pending",
                    actionLabel="View Pending",
                )
            )

        # Sort projects by requests today (most active first)
        project_summaries.sort(key=lambda p: p.requests_today, reverse=True)

        # Fetch approvers once — reused for admin alerts AND onboarding
        all_approvers_list = []
        try:
            all_approvers_list = approver_repo.list_by_company(company_id)
        except Exception as e:
            logger.warning(f"Failed to get approvers: {e}")

        # Admin-only stats: pending team invitations and approver verifications
        pending_team_invitations = None
        pending_approver_verifications = None

        if user_role == "admin":
            try:
                # Count pending and expired team invitations
                pending_invitations = team_invitation_repo.list_by_company(company_id, status="pending")
                pending_team_invitations = len(pending_invitations)

                expired_invitations = team_invitation_repo.list_by_company(company_id, status="expired")
                expired_team_invitations = len(expired_invitations)

                if pending_team_invitations > 0:
                    alerts.append(
                        DashboardAlert(
                            alertType="info",
                            message=f"{pending_team_invitations} pending team invitation{'s' if pending_team_invitations > 1 else ''}",
                            actionUrl="/team/members",
                            actionLabel="View Team",
                        )
                    )

                if expired_team_invitations > 0:
                    alerts.append(
                        DashboardAlert(
                            alertType="warning",
                            message=f"{expired_team_invitations} team invitation{'s' if expired_team_invitations > 1 else ''} expired",
                            actionUrl="/team/members",
                            actionLabel="View Team",
                        )
                    )
            except Exception as e:
                logger.warning(f"Failed to get pending invitations: {e}")

            # Use pre-fetched approvers for admin alerts
            pending_approver_verifications = len(
                [a for a in all_approvers_list if a.status.value == "pending_verify"]
            )
            expired_approver_verifications = len(
                [a for a in all_approvers_list if a.status.value == "expired"]
            )

            if pending_approver_verifications > 0:
                alerts.append(
                    DashboardAlert(
                        alertType="warning",
                        message=f"{pending_approver_verifications} approver{'s' if pending_approver_verifications > 1 else ''} pending verification",
                        actionUrl="/approvers",
                        actionLabel="View Approvers",
                    )
                )

            if expired_approver_verifications > 0:
                alerts.append(
                    DashboardAlert(
                        alertType="error",
                        message=f"{expired_approver_verifications} approver verification{'s' if expired_approver_verifications > 1 else ''} expired",
                        actionUrl="/approvers",
                        actionLabel="View Approvers",
                    )
                )

        # Compute onboarding status (per-environment, show best progress)
        onboarding = None
        try:
            # Reuse pre-fetched approvers
            verified_approvers = [a for a in all_approvers_list if a.status.value == "verified"]

            active_keys = api_key_repo.list_by_company(company_id, active_only=True)
            sdk_keys = [k for k in active_keys if not k.is_personal]

            # Reuse projects already fetched — build full list from env query
            # instead of calling list_by_company again
            all_env_projects = {selected_env: projects}
            best_onboarding = None
            best_score = -1

            for env in available_environments:
                if env not in all_env_projects:
                    all_env_projects[env] = project_repo.list_by_environment(company_id, env)
                env_projects = all_env_projects[env]
                has_project = len(env_projects) > 0

                # Check verified approvers for this env (or global/null)
                has_approver = any(
                    a.environment_id in (env, None) for a in verified_approvers
                )

                # Check policies for this env's projects
                has_policy = False
                for project in env_projects[:5]:
                    env_policies = policy_repo.list_by_project(project.project_id)
                    if len(env_policies) > 0:
                        has_policy = True
                        break

                # Check SDK API keys for this environment (or "all")
                has_api_key = any(k.environment in (env, "all") for k in sdk_keys)

                # Check requests for this env's projects — reuse already-fetched data
                has_first_request = False
                if env == selected_env:
                    has_first_request = total_requests_fetched > 0
                else:
                    # Check if any of the already-fetched requests belong to this env's projects
                    env_project_ids = {p.project_id for p in env_projects}
                    has_first_request = any(r.project_id in env_project_ids for r in all_requests) if has_project else False

                checks = [has_project, has_approver, has_policy, has_api_key, has_first_request]
                score = sum(checks)

                # If any env is fully complete, skip onboarding entirely
                if score == 5:
                    best_onboarding = None
                    best_score = 5
                    break

                if score > best_score:
                    best_score = score
                    best_onboarding = OnboardingStatus(
                        environment=env,
                        hasProject=has_project,
                        hasApprover=has_approver,
                        hasPolicy=has_policy,
                        hasApiKey=has_api_key,
                        hasFirstRequest=has_first_request,
                    )

            if best_score < 5:
                onboarding = best_onboarding
        except Exception as e:
            logger.warning(f"Failed to compute onboarding status: {e}")

        logger.info(
            f"Dashboard stats for {company_id}/{selected_env}: {len(project_summaries)} projects, {total_pending} pending",
            extra={
                "company_id": company_id,
                "environment": selected_env,
                "project_count": len(project_summaries),
                "pending_approvals": total_pending,
            },
        )

        return DashboardStatsResponse(
            environment=selected_env,
            availableEnvironments=available_environments,
            pendingApprovals=total_pending,
            requestsToday=total_requests_today,
            approvalRate7d=round(approval_rate_7d, 1),
            webhookHealth=webhook_health,
            webhookFailures24h=webhook_failures_24h,
            pendingTeamInvitations=pending_team_invitations,
            pendingApproverVerifications=pending_approver_verifications,
            projects=project_summaries,
            alerts=alerts,
            onboarding=onboarding,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get dashboard stats: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve dashboard statistics",
        )
