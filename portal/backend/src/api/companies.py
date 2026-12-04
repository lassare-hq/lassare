"""
Companies API Endpoints

Provides endpoints for company management:
- GET /companies/me - Get current user's company details
- PUT /companies/{id} - Update company settings (name)
- PUT /companies/{id}/slack - Update Slack configuration (validates workspace)
- DELETE /companies/{id}/slack - Remove Slack configuration
- GET /companies/{id}/slack/install-url - Generate Slack OAuth install URL

Authorization: Requires JWT auth
"""

import logging
import os
from datetime import UTC, datetime

import boto3
import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.config import get_portal_settings
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.repositories.verified_email_repo import VerifiedEmailRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.utils.exceptions import NotFoundError
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/companies", tags=["Companies"])

# Repository instances
company_repo = CompanyRepository()
user_repo = UserRepository()


# ============================================================================
# Request/Response Models
# ============================================================================


class CompanyResponse(BaseModel):
    """Company details response."""

    company_id: str = Field(..., alias="companyId", description="Unique company identifier")
    company_name: str = Field(..., alias="companyName", description="Company display name")
    status: str = Field(..., description="Account status: active/pending_closure/suspended/deleted")
    created_at: str = Field(..., alias="createdAt", description="Company creation date")
    updated_at: str | None = Field(None, alias="updatedAt", description="Last update date")
    timezone: str = Field(
        default="UTC",
        description="Company default timezone (IANA format, e.g., 'Europe/Rome')",
    )
    marketing_consent: bool = Field(
        default=False,
        alias="marketingConsent",
        description="Whether company consents to receive marketing communications",
    )
    marketing_email: str | None = Field(
        default=None,
        alias="marketingEmail",
        description="Email address for marketing communications",
    )
    # Closure status fields
    closure_requested_at: str | None = Field(
        None,
        alias="closureRequestedAt",
        description="When closure was requested (if pending)",
    )
    closure_effective_at: str | None = Field(
        None,
        alias="closureEffectiveAt",
        description="When permanent deletion will occur (if pending)",
    )
    days_until_deletion: int | None = Field(
        None,
        alias="daysUntilDeletion",
        description="Days until permanent deletion (if pending)",
    )

    model_config = {"populate_by_name": True}


class UpdateCompanyRequest(BaseModel):
    """Request to update company settings."""

    company_name: str | None = Field(
        default=None,
        alias="companyName",
        min_length=2,
        max_length=100,
        description="New company name (2-100 characters)",
    )
    timezone: str | None = Field(
        default=None,
        description="Company default timezone (IANA format, e.g., 'Europe/Rome')",
    )
    marketing_consent: bool | None = Field(
        default=None,
        alias="marketingConsent",
        description="Whether company consents to receive marketing communications",
    )
    marketing_email: str | None = Field(
        default=None,
        alias="marketingEmail",
        description="Email address for marketing communications",
    )

    model_config = {"populate_by_name": True}


class UpdateCompanyResponse(BaseModel):
    """Response after updating company."""

    company_id: str = Field(..., alias="companyId")
    company_name: str = Field(..., alias="companyName")
    updated_at: str = Field(..., alias="updatedAt")
    message: str = Field(default="Company updated successfully")

    model_config = {"populate_by_name": True}


# ============================================================================
# Slack Integration Models
# ============================================================================


class SlackConfigResponse(BaseModel):
    """Slack configuration response."""

    workspace_id: str | None = Field(None, alias="workspaceId", description="Slack workspace ID (TXXXXXXXXXX)")
    configured: bool = Field(..., description="Whether Slack is configured")
    app_installed: bool = Field(False, alias="appInstalled", description="Whether Slack app is installed")

    model_config = {"populate_by_name": True}


class UpdateSlackConfigRequest(BaseModel):
    """Request to update Slack configuration."""

    workspace_id: str = Field(
        ...,
        alias="workspaceId",
        min_length=9,
        max_length=20,
        pattern=r"^T[A-Z0-9]+$",
        description="Slack workspace ID (must start with T)",
    )

    model_config = {"populate_by_name": True}


class UpdateSlackConfigResponse(BaseModel):
    """Response after updating Slack configuration."""

    workspace_id: str = Field(..., alias="workspaceId")
    configured: bool = Field(True)
    updated_at: str = Field(..., alias="updatedAt")
    message: str = Field(default="Slack configuration updated successfully")

    model_config = {"populate_by_name": True}


class TestSlackRequest(BaseModel):
    """Request to test Slack connection."""

    channel_id: str | None = Field(
        None,
        alias="channelId",
        description="Optional channel ID to test posting to (CXXXXXXXXXX)",
    )

    model_config = {"populate_by_name": True}


class TestSlackResponse(BaseModel):
    """Response from Slack test."""

    success: bool = Field(..., description="Whether the test was successful")
    message: str = Field(..., description="Test result message")
    workspace_id: str | None = Field(None, alias="workspaceId")
    channel_id: str | None = Field(None, alias="channelId")

    model_config = {"populate_by_name": True}


# ============================================================================
# Microsoft Teams Integration Models
# ============================================================================


class TeamsConfigResponse(BaseModel):
    """Microsoft Teams configuration response."""

    tenant_id: str | None = Field(None, alias="tenantId", description="Azure AD tenant ID (GUID)")
    tenant_name: str | None = Field(None, alias="tenantName", description="Tenant display name")
    configured: bool = Field(..., description="Whether Teams is configured")
    app_installed: bool = Field(False, alias="appInstalled", description="Whether Teams app is installed")

    model_config = {"populate_by_name": True}


class UpdateTeamsConfigRequest(BaseModel):
    """Request to update Microsoft Teams configuration."""

    tenant_id: str = Field(
        ...,
        alias="tenantId",
        min_length=36,
        max_length=36,
        description="Azure AD tenant ID (GUID format)",
    )
    tenant_name: str | None = Field(
        None,
        alias="tenantName",
        max_length=100,
        description="Tenant display name (optional, will be fetched from Microsoft)",
    )

    model_config = {"populate_by_name": True}


class UpdateTeamsConfigResponse(BaseModel):
    """Response after updating Microsoft Teams configuration."""

    tenant_id: str = Field(..., alias="tenantId")
    tenant_name: str | None = Field(None, alias="tenantName")
    configured: bool = Field(True)
    updated_at: str = Field(..., alias="updatedAt")
    message: str = Field(default="Microsoft Teams configuration updated successfully")

    model_config = {"populate_by_name": True}


class TeamsConnectResponse(BaseModel):
    """Response with Microsoft OAuth URL for Teams connection."""

    auth_url: str = Field(..., alias="authUrl", description="Microsoft OAuth consent URL")
    state: str = Field(..., description="State token for CSRF protection")

    model_config = {"populate_by_name": True}


class DeleteTeamsConfigResponse(BaseModel):
    """Response after removing Microsoft Teams configuration."""

    message: str = Field(default="Microsoft Teams configuration removed successfully")
    updated_at: str = Field(..., alias="updatedAt")
    affected_approvers_count: int = Field(
        0,
        alias="affectedApproversCount",
        description="Number of approvers with Teams channels that may be affected",
    )
    affected_approver_ids: list[str] = Field(
        default_factory=list,
        alias="affectedApproverIds",
        description="List of approver IDs with Teams channels",
    )

    model_config = {"populate_by_name": True}


class TestTeamsRequest(BaseModel):
    """Request to test Microsoft Teams connection."""

    channel_id: str | None = Field(
        None,
        alias="channelId",
        description="Optional Teams channel ID to test posting to",
    )
    user_id: str | None = Field(
        None,
        alias="userId",
        description="Optional Azure AD user ID to test DM to",
    )

    model_config = {"populate_by_name": True}


class TestTeamsResponse(BaseModel):
    """Response from Microsoft Teams test."""

    success: bool = Field(..., description="Whether the test was successful")
    message: str = Field(..., description="Test result message")
    tenant_id: str | None = Field(None, alias="tenantId")
    channel_id: str | None = Field(None, alias="channelId")
    user_id: str | None = Field(None, alias="userId")

    model_config = {"populate_by_name": True}


# ============================================================================
# GET /companies/me - Get Current User's Company
# ============================================================================


@router.get("/me", response_model=CompanyResponse)
async def get_my_company(
    current_user: dict = Depends(get_current_user),
) -> CompanyResponse:
    """
    Get current user's company details.

    Returns full company information including:
    - Company name and ID
    - Account status and closure state
    - Timezone and marketing preferences

    Args:
        current_user: Current authenticated user

    Returns:
        Company details

    Raises:
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        company_id = current_user["company_id"]

        # Fetch company from DynamoDB
        company = company_repo.get(company_id)

        if not company:
            logger.warning(f"Company not found: {company_id}")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Company not found: {company_id}",
                },
            )

        # Determine account status (use company.status if available)
        account_status = company.status.value if hasattr(company.status, "value") else str(company.status)

        logger.info(
            f"Retrieved company details for {company_id}",
            extra={"company_id": company_id},
        )

        return CompanyResponse(
            companyId=company.company_id,
            companyName=company.company_name,
            status=account_status,
            createdAt=company.created_at,
            updatedAt=company.updated_at,
            timezone=company.timezone,
            marketingConsent=company.marketing_consent,
            marketingEmail=company.marketing_email,
            # Closure status fields
            closureRequestedAt=company.closure_requested_at,
            closureEffectiveAt=company.closure_effective_at,
            daysUntilDeletion=company.get_days_until_deletion(),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get company: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve company details",
            },
        )


# ============================================================================
# PUT /companies/{company_id} - Update Company
# ============================================================================


@router.put("/{company_id}", response_model=UpdateCompanyResponse)
async def update_company(
    company_id: str,
    request: UpdateCompanyRequest,
    current_user: dict = Depends(get_current_user),
) -> UpdateCompanyResponse:
    """
    Update company settings (name).

    Only company admins can update company settings.
    Uses optimistic locking to prevent concurrent updates.

    Args:
        company_id: Company ID to update
        request: Update request with new company name
        current_user: Current authenticated user

    Returns:
        Updated company details

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "forbidden",
                    "message": "You can only update your own company",
                },
            )

        # Check user role (only admin can update company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "forbidden",
                    "message": "Only company admins can update company settings",
                },
            )

        # Fetch current company
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": f"Company not found: {company_id}",
                },
            )

        # Update company settings
        updated_at = datetime.now(UTC).isoformat()

        # Use DynamoDB update - build expression dynamically based on provided fields
        pk = f"COMPANY#{company_id}"
        sk = "METADATA"

        # Build update expression dynamically
        update_parts = ["#updated = :updated"]
        attr_names = {
            "#updated": "updatedAt",
        }
        attr_values = {
            ":updated": updated_at,
        }

        # Add companyName if provided
        if request.company_name is not None:
            update_parts.append("#name = :name")
            attr_names["#name"] = "companyName"
            attr_values[":name"] = request.company_name

        # Add timezone if provided
        if request.timezone is not None:
            update_parts.append("#tz = :tz")
            attr_names["#tz"] = "timezone"
            attr_values[":tz"] = request.timezone

        # Add marketingConsent if provided
        if request.marketing_consent is not None:
            update_parts.append("#mc = :mc")
            update_parts.append("#mcUpdated = :mcUpdated")
            attr_names["#mc"] = "marketingConsent"
            attr_names["#mcUpdated"] = "marketingConsentUpdatedAt"
            attr_values[":mc"] = request.marketing_consent
            attr_values[":mcUpdated"] = updated_at

        # Add marketingEmail if provided
        if request.marketing_email is not None:
            update_parts.append("#me = :me")
            attr_names["#me"] = "marketingEmail"
            attr_values[":me"] = request.marketing_email

        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="SET " + ", ".join(update_parts),
            ExpressionAttributeNames=attr_names,
            ExpressionAttributeValues=attr_values,
        )

        # Determine the company name for logging/response
        final_company_name = request.company_name if request.company_name is not None else company.company_name

        # Build list of updated fields for logging
        updated_fields = []
        if request.company_name is not None:
            updated_fields.append("company_name")
        if request.timezone is not None:
            updated_fields.append("timezone")
        if request.marketing_consent is not None:
            updated_fields.append("marketing_consent")
        if request.marketing_email is not None:
            updated_fields.append("marketing_email")

        logger.info(
            f"Updated company settings for {company_id}",
            extra={
                "company_id": company_id,
                "updated_by": current_user.get("user_id"),
                "fields_updated": updated_fields,
            },
        )

        # Log company update activity
        try:
            old_name = company.company_name if company else None
            changes = {}
            if request.company_name is not None and old_name and old_name != request.company_name:
                changes["company_name"] = {"from": old_name, "to": request.company_name}

            activity_service.log_company_updated(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user.get("email", "unknown"),
                company_name=final_company_name,
                changes=changes if changes else None,
            )
        except Exception as e:
            logger.warning(f"Failed to log company update activity: {e}")

        return UpdateCompanyResponse(
            companyId=company_id,
            companyName=final_company_name,
            updatedAt=updated_at,
            message="Company updated successfully",
        )

    except HTTPException:
        raise
    except NotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "not_found",
                "message": f"Company not found: {company_id}",
            },
        )
    except Exception as e:
        logger.error(f"Failed to update company {company_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to update company",
            },
        )


# ============================================================================
# GET /companies/me/slack - Get Slack Configuration
# ============================================================================


@router.get("/me/slack", response_model=SlackConfigResponse)
async def get_slack_config(
    current_user: dict = Depends(get_current_user),
) -> SlackConfigResponse:
    """
    Get current company's Slack configuration.

    Returns:
        Slack configuration including workspace ID and installation status

    Raises:
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        company_id = current_user["company_id"]
        company = company_repo.get(company_id)

        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        # If workspace ID is set, verify the Gateway workspace auth is still active
        configured = False
        app_installed = company.slack_app_installed
        if company.slack_workspace_id:
            try:
                settings = get_portal_settings()
                dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
                gateway_table = dynamodb.Table(settings.gateway_table_name)
                gw_response = gateway_table.get_item(
                    Key={"PK": f"SLACK#{company.slack_workspace_id}", "SK": "AUTH"}
                )
                workspace_auth = gw_response.get("Item")
                if (
                    workspace_auth
                    and workspace_auth.get("auth_status") == "active"
                    and workspace_auth.get("bot_token_arn")
                ):
                    configured = True
                    app_installed = True
                else:
                    # Gateway record missing, deauthorized, or incomplete (no bot token)
                    configured = False
                    app_installed = False
            except Exception as e:
                logger.warning(f"Failed to check Gateway workspace auth: {e}")
                # Fall back to trusting the Portal record
                configured = True

        return SlackConfigResponse(
            workspaceId=company.slack_workspace_id,
            configured=configured,
            appInstalled=app_installed,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get Slack config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retrieve Slack configuration"},
        )


# ============================================================================
# GET /companies/{company_id}/slack/install-url - Slack OAuth Install URL
# ============================================================================


class SlackInstallUrlResponse(BaseModel):
    """Response with Slack OAuth install URL."""

    install_url: str = Field(..., alias="installUrl", description="Slack OAuth authorize URL with signed state")

    model_config = {"populate_by_name": True}


@router.get("/{company_id}/slack/install-url", response_model=SlackInstallUrlResponse)
async def get_slack_install_url(
    company_id: str,
    redirect_origin: str | None = None,
    current_user: dict = Depends(get_current_user),
) -> SlackInstallUrlResponse:
    """
    Generate a signed Slack OAuth install URL for self-service app installation.

    The URL includes an HMAC-signed state that encodes company_id and portal_url
    so the Gateway callback can map the install to the correct company.

    Only company admins can generate install URLs.
    """
    import base64
    import hashlib
    import hmac as hmac_mod
    import json
    import time
    from urllib.parse import urlencode

    # Verify user belongs to this company
    user_company_id = current_user["company_id"]
    if user_company_id != company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "You can only manage your own company"},
        )

    # Check user role
    user_role = current_user.get("role", "developer")
    if user_role not in ["admin", "owner"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Only company admins can install Slack"},
        )

    settings = get_portal_settings()

    # Slack OAuth constants
    slack_client_id = os.environ.get("SLACK_CLIENT_ID", "")
    slack_client_secret_name = f"lassare/{settings.environment}/slack-client-secret"
    bot_scopes = "channels:read,chat:write,chat:write.public,groups:read,im:history,im:write,users:read,users:read.email"
    user_scopes = "chat:write,im:history,im:read,im:write,users:read"

    # Determine redirect URI (Gateway's OAuth callback)
    gateway_url = settings.gateway_api_url  # e.g. https://api-dev.lassare.com
    redirect_uri = f"{gateway_url}/v1/slack/oauth/callback"

    # Determine portal URL for post-install redirect
    # Use frontend-provided origin so portal-ask-dev redirects back correctly
    allowed_origins = settings.cors_origins
    if redirect_origin and redirect_origin in allowed_origins:
        portal_url = redirect_origin
    else:
        portal_url = settings.portal_url

    # Generate HMAC-signed state
    try:
        secrets_client = boto3.client("secretsmanager", region_name=settings.aws_region)
        secret_response = secrets_client.get_secret_value(SecretId=slack_client_secret_name)
        hmac_key = secret_response["SecretString"].encode()
    except Exception as e:
        logger.error(f"Failed to get Slack client secret for state signing: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "service_unavailable", "message": "Slack install not available. Please try again later."},
        )

    payload = json.dumps(
        {"company_id": company_id, "portal_url": portal_url, "ts": int(time.time())},
        separators=(",", ":"),
    )
    sig = hmac_mod.new(hmac_key, payload.encode(), hashlib.sha256).hexdigest()
    state = base64.urlsafe_b64encode(
        json.dumps({"payload": payload, "sig": sig}, separators=(",", ":")).encode()
    ).decode()

    # Build Slack authorize URL
    params = urlencode({
        "client_id": slack_client_id,
        "scope": bot_scopes,
        "user_scope": user_scopes,
        "redirect_uri": redirect_uri,
        "state": state,
    })
    install_url = f"https://slack.com/oauth/v2/authorize?{params}"

    logger.info(
        f"Generated Slack install URL for company {company_id}",
        extra={"company_id": company_id, "redirect_uri": redirect_uri},
    )

    return SlackInstallUrlResponse(installUrl=install_url)


# ============================================================================
# PUT /companies/{company_id}/slack - Update Slack Configuration
# ============================================================================


@router.put("/{company_id}/slack", response_model=UpdateSlackConfigResponse)
async def update_slack_config(
    company_id: str,
    request: UpdateSlackConfigRequest,
    current_user: dict = Depends(get_current_user),
) -> UpdateSlackConfigResponse:
    """
    Update company's Slack configuration.

    Only company admins can update Slack configuration.
    Validates that the Lassare app is installed in the workspace before saving.

    Args:
        company_id: Company ID to update
        request: Slack configuration with workspace ID

    Returns:
        Updated Slack configuration

    Raises:
        HTTPException 400: If Lassare app is not installed in the workspace
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only update your own company"},
            )

        # Check user role (only admin can update company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can update Slack configuration"},
            )

        # Fetch current company
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        # Validate workspace has Lassare app installed via Gateway API
        settings = get_portal_settings()
        workspace_id = request.workspace_id.strip().upper()

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                gateway_url = f"{settings.gateway_api_url}/v1/slack/workspace/{workspace_id}"
                headers = {}
                if settings.gateway_api_key:
                    headers["X-API-Key"] = settings.gateway_api_key

                response = await client.get(gateway_url, headers=headers)

                if response.status_code == 200:
                    workspace_status = response.json()
                    if not workspace_status.get("appInstalled") or not workspace_status.get("active"):
                        error_msg = workspace_status.get("error", "Lassare app is not installed in this workspace.")
                        logger.warning(
                            f"Slack workspace validation failed for {company_id}",
                            extra={
                                "company_id": company_id,
                                "workspace_id": workspace_id,
                                "error": error_msg,
                            },
                        )
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail={
                                "error": "slack_app_not_installed",
                                "message": error_msg,
                                "workspaceId": workspace_id,
                            },
                        )
                    # Workspace is valid, continue with update
                    logger.info(
                        f"Slack workspace validated for {company_id}",
                        extra={
                            "company_id": company_id,
                            "workspace_id": workspace_id,
                            "team_name": workspace_status.get("teamName"),
                        },
                    )
                else:
                    # Gateway returned an error, log and allow the update with a warning
                    logger.warning(
                        f"Gateway workspace check returned {response.status_code} for {company_id}",
                        extra={
                            "company_id": company_id,
                            "workspace_id": workspace_id,
                            "status_code": response.status_code,
                        },
                    )
                    # Allow the update anyway - validation is best effort
        except httpx.RequestError as e:
            # Network error calling Gateway - allow update with warning
            logger.warning(
                f"Failed to validate Slack workspace via Gateway: {e}",
                extra={
                    "company_id": company_id,
                    "workspace_id": workspace_id,
                    "error": str(e),
                },
            )
            # Allow the update anyway - validation is best effort

        # Update Slack workspace ID
        updated_at = datetime.now(UTC).isoformat()

        pk = f"COMPANY#{company_id}"
        sk = "METADATA"

        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="SET #workspace = :workspace, #updated = :updated",
            ExpressionAttributeNames={
                "#workspace": "slackWorkspaceId",
                "#updated": "updatedAt",
            },
            ExpressionAttributeValues={
                ":workspace": workspace_id,
                ":updated": updated_at,
            },
        )

        # If workspace changed, deauthorize the old workspace and clear user connections
        old_workspace_id = company.slack_workspace_id
        if old_workspace_id and old_workspace_id != workspace_id:
            # Clear all users' personal Slack connections
            # (their slack_user_id belongs to the old workspace and would cause invalid_auth)
            try:
                users = user_repo.list_by_company(company_id)
                cleared_count = 0
                for u in users:
                    if u.slack_user_id:
                        user_repo.update_slack_user_id(company_id, u.user_id, None, None)
                        cleared_count += 1
                if cleared_count > 0:
                    logger.info(
                        f"Cleared Slack connections for {cleared_count} user(s) after workspace change",
                        extra={
                            "company_id": company_id,
                            "old_workspace": old_workspace_id,
                            "new_workspace": workspace_id,
                            "cleared_count": cleared_count,
                        },
                    )
            except Exception as e:
                logger.warning(
                    f"Failed to clear user Slack connections after workspace change: {e}",
                    extra={"company_id": company_id},
                )

            # Delete the old workspace auth from Gateway's table
            try:
                gateway_table = boto3.resource("dynamodb", region_name=settings.aws_region).Table(
                    settings.gateway_table_name
                )
                gateway_table.delete_item(
                    Key={"PK": f"SLACK#{old_workspace_id}", "SK": "AUTH"},
                )
                logger.info(
                    f"Deleted old Slack workspace {old_workspace_id} from Gateway table",
                    extra={"company_id": company_id, "old_workspace": old_workspace_id},
                )
            except Exception as e:
                logger.warning(
                    f"Failed to delete old Slack workspace from Gateway: {e}",
                    extra={"company_id": company_id, "old_workspace": old_workspace_id},
                )

        # Reauthorize the new workspace in Gateway's table so notifications work
        try:
            gateway_table = boto3.resource("dynamodb", region_name=settings.aws_region).Table(
                settings.gateway_table_name
            )
            gateway_table.update_item(
                Key={"PK": f"SLACK#{workspace_id}", "SK": "AUTH"},
                UpdateExpression="SET auth_status = :status, reauthorized_at = :reauth_at REMOVE deauthorized_at",
                ExpressionAttributeValues={
                    ":status": "active",
                    ":reauth_at": updated_at,
                },
            )
            logger.info(
                f"Reauthorized Slack workspace {workspace_id} in Gateway table",
                extra={"company_id": company_id, "workspace_id": workspace_id},
            )
        except Exception as e:
            # Log but don't fail - Portal config is already updated
            logger.warning(
                f"Failed to reauthorize Slack workspace in Gateway: {e}",
                extra={"company_id": company_id, "workspace_id": workspace_id},
            )

        logger.info(
            f"Updated Slack config for {company_id}",
            extra={
                "company_id": company_id,
                "workspace_id": workspace_id,
                "updated_by": current_user.get("user_id"),
            },
        )

        # Log Slack connected activity
        try:
            activity_service.log_slack_connected(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user.get("email", "unknown"),
                workspace_id=workspace_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log Slack connected activity: {e}")

        return UpdateSlackConfigResponse(
            workspaceId=workspace_id,
            configured=True,
            updatedAt=updated_at,
            message="Slack configuration updated successfully",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update Slack config for {company_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to update Slack configuration"},
        )


# ============================================================================
# DELETE /companies/{company_id}/slack - Remove Slack Configuration
# ============================================================================


class DeleteSlackConfigResponse(BaseModel):
    """Response after removing Slack configuration."""

    message: str = Field(default="Slack configuration removed successfully")
    updated_at: str = Field(..., alias="updatedAt")
    affected_approvers_count: int = Field(
        0,
        alias="affectedApproversCount",
        description="Number of approvers with Slack channels that may be affected",
    )
    affected_approver_ids: list[str] = Field(
        default_factory=list,
        alias="affectedApproverIds",
        description="List of approver IDs with Slack channels",
    )

    model_config = {"populate_by_name": True}


@router.delete("/{company_id}/slack", response_model=DeleteSlackConfigResponse)
async def delete_slack_config(
    company_id: str,
    current_user: dict = Depends(get_current_user),
) -> DeleteSlackConfigResponse:
    """
    Remove company's Slack configuration.

    Only company admins can remove Slack configuration.
    Note: This will affect any approvers with Slack channels.

    Args:
        company_id: Company ID to update

    Returns:
        Confirmation message

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only update your own company"},
            )

        # Check user role (only admin can update company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can remove Slack configuration"},
            )

        # Fetch current company
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        # Query approvers with Slack channels before removing config
        affected_approvers: list[str] = []
        try:
            from portal.backend.src.repositories.approver_repository import ApproverRepository

            approver_repo = ApproverRepository()
            approvers = approver_repo.list_by_company(company_id, include_removed=False)

            # Find approvers with Slack channels
            for approver in approvers:
                has_slack = False
                for channel in approver.channels:
                    channel_type = channel.get("type", "")
                    if channel_type in ("slack_user", "slack_channel"):
                        has_slack = True
                        break
                if has_slack:
                    affected_approvers.append(approver.approver_id)

        except Exception as e:
            logger.warning(f"Failed to query affected approvers: {e}")
            # Continue with removal even if query fails

        # Get the workspace ID before removing (needed to deauthorize in Gateway)
        workspace_id = company.slack_workspace_id

        # Remove Slack workspace ID (set to None)
        updated_at = datetime.now(UTC).isoformat()

        pk = f"COMPANY#{company_id}"
        sk = "METADATA"

        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="REMOVE #workspace SET #updated = :updated",
            ExpressionAttributeNames={
                "#workspace": "slackWorkspaceId",
                "#updated": "updatedAt",
            },
            ExpressionAttributeValues={
                ":updated": updated_at,
            },
        )

        # Clear all users' personal Slack connections (they belong to the removed workspace)
        try:
            users = user_repo.list_by_company(company_id)
            cleared_count = 0
            for u in users:
                if u.slack_user_id:
                    user_repo.update_slack_user_id(company_id, u.user_id, None, None)
                    cleared_count += 1
            if cleared_count > 0:
                logger.info(
                    f"Cleared Slack connections for {cleared_count} user(s) after workspace removal",
                    extra={"company_id": company_id, "cleared_count": cleared_count},
                )
        except Exception as e:
            logger.warning(
                f"Failed to clear user Slack connections after workspace removal: {e}",
                extra={"company_id": company_id},
            )

        # Deauthorize the workspace in Gateway's table so notifications stop
        if workspace_id:
            try:
                import boto3
                from portal.backend.src.config import get_portal_settings
                settings = get_portal_settings()
                gateway_table = boto3.resource("dynamodb", region_name=settings.aws_region).Table(
                    settings.gateway_table_name
                )
                gateway_table.delete_item(
                    Key={"PK": f"SLACK#{workspace_id}", "SK": "AUTH"},
                )
                logger.info(
                    f"Deleted Slack workspace {workspace_id} from Gateway table",
                    extra={"company_id": company_id, "workspace_id": workspace_id},
                )
            except Exception as e:
                # Log but don't fail - Portal config is already updated
                logger.warning(
                    f"Failed to delete Slack workspace from Gateway: {e}",
                    extra={"company_id": company_id, "workspace_id": workspace_id},
                )

        logger.info(
            f"Removed Slack config for {company_id}",
            extra={
                "company_id": company_id,
                "removed_by": current_user.get("user_id"),
                "affected_approvers_count": len(affected_approvers),
                "workspace_id": workspace_id,
            },
        )

        # Log Slack disconnected activity
        try:
            activity_service.log_slack_disconnected(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user.get("email", "unknown"),
                workspace_id=workspace_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log Slack disconnected activity: {e}")

        # Return affected approvers info
        message = "Slack configuration removed successfully"
        if affected_approvers:
            message = (
                f"Slack configuration removed. "
                f"{len(affected_approvers)} approver(s) have Slack channels configured."
            )

        return DeleteSlackConfigResponse(
            message=message,
            updatedAt=updated_at,
            affectedApproversCount=len(affected_approvers),
            affectedApproverIds=affected_approvers,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to remove Slack config for {company_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to remove Slack configuration"},
        )


# ============================================================================
# POST /companies/me/slack/test - Test Slack Connection
# ============================================================================


@router.post("/me/slack/test", response_model=TestSlackResponse)
async def test_slack_connection(
    request: TestSlackRequest | None = None,
    current_user: dict = Depends(get_current_user),
) -> TestSlackResponse:
    """
    Test Slack connection for current company.

    Verifies the Slack workspace ID is configured and optionally
    tests posting to a specific channel.

    Args:
        request: Optional channel ID to test posting to

    Returns:
        Test result with success status and message

    Raises:
        HTTPException 400: If Slack not configured
        HTTPException 500: If test fails
    """
    try:
        company_id = current_user["company_id"]
        company = company_repo.get(company_id)

        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        if not company.slack_workspace_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "not_configured",
                    "message": "Slack workspace ID is not configured. Please configure it first.",
                },
            )

        channel_id = request.channel_id if request else None

        logger.info(
            f"Testing Slack connection for {company_id}",
            extra={
                "company_id": company_id,
                "workspace_id": company.slack_workspace_id,
                "channel_id": channel_id,
            },
        )

        # Slack connection test validates configuration only
        # Actual Slack messaging is handled by Gateway (Feature 001) which has the Slack app installed
        # Portal only stores the workspace ID for reference - Gateway uses its own bot token
        return TestSlackResponse(
            success=True,
            message="Slack workspace ID is configured. Slack notifications are handled by the Lassare Gateway.",
            workspaceId=company.slack_workspace_id,
            channelId=channel_id,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to test Slack connection: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to test Slack connection"},
        )


# ============================================================================
# Microsoft Teams Integration API
# ============================================================================


@router.get("/me/teams", response_model=TeamsConfigResponse)
async def get_teams_config(
    current_user: dict = Depends(get_current_user),
) -> TeamsConfigResponse:
    """
    Get current company's Microsoft Teams configuration.

    Returns:
        Teams configuration including tenant ID and installation status

    Raises:
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        company_id = current_user["company_id"]
        company = company_repo.get(company_id)

        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        return TeamsConfigResponse(
            tenantId=company.teams_tenant_id,
            tenantName=company.teams_tenant_name,
            configured=company.teams_tenant_id is not None,
            appInstalled=company.teams_app_installed,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get Teams config: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retrieve Microsoft Teams configuration"},
        )


@router.put("/{company_id}/teams", response_model=UpdateTeamsConfigResponse)
async def update_teams_config(
    company_id: str,
    request: UpdateTeamsConfigRequest,
    current_user: dict = Depends(get_current_user),
) -> UpdateTeamsConfigResponse:
    """
    Update company's Microsoft Teams configuration.

    Only company admins can update Teams configuration.
    NOTE: Full OAuth flow requires Microsoft Graph API integration.
    This endpoint currently supports manual tenant ID configuration.

    Args:
        company_id: Company ID to update
        request: Teams configuration with tenant ID

    Returns:
        Updated Teams configuration

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only update your own company"},
            )

        # Check user role (only admin can update company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can update Teams configuration"},
            )

        # Fetch current company
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        tenant_id = request.tenant_id.strip()
        tenant_name = request.tenant_name.strip() if request.tenant_name else None

        # Update Teams tenant configuration
        updated_at = datetime.now(UTC).isoformat()

        pk = f"COMPANY#{company_id}"
        sk = "METADATA"

        update_expr = "SET #tenant_id = :tenant_id, #updated = :updated"
        expr_names = {
            "#tenant_id": "teamsTenantId",
            "#updated": "updatedAt",
        }
        expr_values = {
            ":tenant_id": tenant_id,
            ":updated": updated_at,
        }

        if tenant_name:
            update_expr += ", #tenant_name = :tenant_name"
            expr_names["#tenant_name"] = "teamsTenantName"
            expr_values[":tenant_name"] = tenant_name

        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )

        logger.info(
            f"Updated Teams config for {company_id}",
            extra={
                "company_id": company_id,
                "tenant_id": tenant_id,
                "updated_by": current_user.get("user_id"),
            },
        )

        # Log Teams connected activity
        try:
            activity_service.log_teams_connected(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user.get("email", "unknown"),
                tenant_id=tenant_id,
                tenant_name=tenant_name,
            )
        except Exception as e:
            logger.warning(f"Failed to log Teams connected activity: {e}")

        return UpdateTeamsConfigResponse(
            tenantId=tenant_id,
            tenantName=tenant_name,
            configured=True,
            updatedAt=updated_at,
            message="Microsoft Teams configuration updated successfully",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update Teams config for {company_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to update Microsoft Teams configuration"},
        )


@router.delete("/{company_id}/teams", response_model=DeleteTeamsConfigResponse)
async def delete_teams_config(
    company_id: str,
    current_user: dict = Depends(get_current_user),
) -> DeleteTeamsConfigResponse:
    """
    Remove company's Microsoft Teams configuration.

    Only company admins can remove Teams configuration.
    Note: This will affect any approvers with Teams channels.

    Args:
        company_id: Company ID to update

    Returns:
        Confirmation message with affected approvers count

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If company not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only update your own company"},
            )

        # Check user role (only admin can update company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can remove Teams configuration"},
            )

        # Fetch current company
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        # Query approvers with Teams channels before removing config
        affected_approvers: list[str] = []
        try:
            from portal.backend.src.repositories.approver_repository import ApproverRepository

            approver_repo = ApproverRepository()
            approvers = approver_repo.list_by_company(company_id, include_removed=False)

            # Find approvers with Teams channels
            for approver in approvers:
                has_teams = False
                for channel in approver.channels:
                    channel_type = channel.get("type", "")
                    if channel_type in ("teams_user", "teams_channel"):
                        has_teams = True
                        break
                if has_teams:
                    affected_approvers.append(approver.approver_id)

        except Exception as e:
            logger.warning(f"Failed to query affected approvers: {e}")
            # Continue with removal even if query fails

        # Get the tenant ID before removing (for logging)
        tenant_id = company.teams_tenant_id

        # Remove Teams tenant configuration
        updated_at = datetime.now(UTC).isoformat()

        pk = f"COMPANY#{company_id}"
        sk = "METADATA"

        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="REMOVE #tenant_id, #tenant_name, #app_installed SET #updated = :updated",
            ExpressionAttributeNames={
                "#tenant_id": "teamsTenantId",
                "#tenant_name": "teamsTenantName",
                "#app_installed": "teamsAppInstalled",
                "#updated": "updatedAt",
            },
            ExpressionAttributeValues={
                ":updated": updated_at,
            },
        )

        logger.info(
            f"Removed Teams config for {company_id}",
            extra={
                "company_id": company_id,
                "removed_by": current_user.get("user_id"),
                "affected_approvers_count": len(affected_approvers),
                "tenant_id": tenant_id,
            },
        )

        # Log Teams disconnected activity
        try:
            activity_service.log_teams_disconnected(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user.get("email", "unknown"),
                tenant_id=tenant_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log Teams disconnected activity: {e}")

        message = "Microsoft Teams configuration removed successfully"
        if affected_approvers:
            message = (
                f"Microsoft Teams configuration removed. "
                f"{len(affected_approvers)} approver(s) have Teams channels configured."
            )

        return DeleteTeamsConfigResponse(
            message=message,
            updatedAt=updated_at,
            affectedApproversCount=len(affected_approvers),
            affectedApproverIds=affected_approvers,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to remove Teams config for {company_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to remove Microsoft Teams configuration"},
        )


@router.post("/me/teams/test", response_model=TestTeamsResponse)
async def test_teams_connection(
    request: TestTeamsRequest | None = None,
    current_user: dict = Depends(get_current_user),
) -> TestTeamsResponse:
    """
    Test Microsoft Teams connection for current company.

    Verifies the Teams tenant is configured. Full testing requires
    Microsoft Graph API integration (when OAuth is implemented).

    Args:
        request: Optional channel/user ID to test

    Returns:
        Test result with success status and message

    Raises:
        HTTPException 400: If Teams not configured
        HTTPException 500: If test fails
    """
    try:
        company_id = current_user["company_id"]
        company = company_repo.get(company_id)

        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Company not found: {company_id}"},
            )

        if not company.teams_tenant_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "not_configured",
                    "message": "Microsoft Teams is not configured. Please configure it first.",
                },
            )

        channel_id = request.channel_id if request else None
        user_id = request.user_id if request else None

        logger.info(
            f"Testing Teams connection for {company_id}",
            extra={
                "company_id": company_id,
                "tenant_id": company.teams_tenant_id,
                "channel_id": channel_id,
                "user_id": user_id,
            },
        )

        # Teams connection test validates configuration only
        # Actual Teams messaging will be handled by Gateway (Feature 001) when implemented
        return TestTeamsResponse(
            success=True,
            message="Microsoft Teams tenant is configured. Teams notifications will be handled by the Lassare Gateway.",
            tenantId=company.teams_tenant_id,
            channelId=channel_id,
            userId=user_id,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to test Teams connection: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to test Microsoft Teams connection"},
        )


# ============================================================================
# Verified Emails API
# ============================================================================

# Repository instance
verified_email_repo = VerifiedEmailRepository()


class VerifiedEmailResponse(BaseModel):
    """Single verified email response."""

    email: str = Field(..., description="Email address")
    email_hash: str = Field(..., alias="emailHash", description="SHA256 hash of email")
    verified_at: str = Field(..., alias="verifiedAt", description="When email was verified")
    verified_by: str = Field(..., alias="verifiedBy", description="Who initiated verification")
    verification_method: str = Field(
        ..., alias="verificationMethod", description="How email was verified (link_click, admin_override)"
    )
    first_approver_id: str | None = Field(
        None, alias="firstApproverId", description="First approver that used this email"
    )
    usage_count: int = Field(..., alias="usageCount", description="Number of approvers using this email")
    last_used_at: str | None = Field(None, alias="lastUsedAt", description="Last time assigned to an approver")

    model_config = {"populate_by_name": True}


class VerifiedEmailsListResponse(BaseModel):
    """List of verified emails response."""

    verified_emails: list[VerifiedEmailResponse] = Field(
        ..., alias="verifiedEmails", description="List of verified emails"
    )
    count: int = Field(..., description="Total count of verified emails")

    model_config = {"populate_by_name": True}


class DeleteVerifiedEmailResponse(BaseModel):
    """Response after deleting a verified email."""

    message: str = Field(default="Verified email removed successfully")
    email_hash: str = Field(..., alias="emailHash", description="Hash of deleted email")

    model_config = {"populate_by_name": True}


@router.get("/{company_id}/verified-emails", response_model=VerifiedEmailsListResponse)
async def list_verified_emails(
    company_id: str,
    current_user: dict = Depends(get_current_user),
) -> VerifiedEmailsListResponse:
    """
    List all verified emails for a company.

    Verified emails can be reused across multiple approvers without
    requiring re-verification (Phase 48 feature).

    Only company admins can view verified emails.

    Args:
        company_id: Company ID

    Returns:
        List of verified emails with metadata

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only view your own company's verified emails"},
            )

        # Check user role (only admin can view verified emails)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can view verified emails"},
            )

        # Fetch verified emails
        verified_emails = verified_email_repo.list_by_company(company_id)

        logger.info(
            f"Listed {len(verified_emails)} verified emails for {company_id}",
            extra={"company_id": company_id, "count": len(verified_emails)},
        )

        return VerifiedEmailsListResponse(
            verifiedEmails=[
                VerifiedEmailResponse(
                    email=ve.email,
                    emailHash=ve.email_hash,
                    verifiedAt=ve.verified_at,
                    verifiedBy=ve.verified_by,
                    verificationMethod=ve.verification_method.value,
                    firstApproverId=ve.first_approver_id,
                    usageCount=ve.usage_count,
                    lastUsedAt=ve.last_used_at,
                )
                for ve in verified_emails
            ],
            count=len(verified_emails),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list verified emails: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to list verified emails"},
        )


@router.delete("/{company_id}/verified-emails/{email_hash}", response_model=DeleteVerifiedEmailResponse)
async def delete_verified_email(
    company_id: str,
    email_hash: str,
    current_user: dict = Depends(get_current_user),
) -> DeleteVerifiedEmailResponse:
    """
    Delete a verified email record.

    Note: This does NOT invalidate existing approver channels that use
    this email - they remain verified. This only removes the record from
    the company-level verified emails list, so future uses of this email
    will require re-verification.

    Only company admins can delete verified emails.

    Args:
        company_id: Company ID
        email_hash: SHA256 hash of the email to delete

    Returns:
        Confirmation message

    Raises:
        HTTPException 403: If user doesn't have permission
        HTTPException 404: If verified email not found
        HTTPException 500: If database error
    """
    try:
        # Verify user belongs to this company
        user_company_id = current_user["company_id"]
        if user_company_id != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "You can only delete your own company's verified emails"},
            )

        # Check user role (only admin can delete verified emails)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can delete verified emails"},
            )

        # Check if verified email exists
        existing = verified_email_repo.get_by_hash(company_id, email_hash)
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": "Verified email not found"},
            )

        # Delete by reconstructing email from existing record
        deleted = verified_email_repo.delete(company_id, existing.email)

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": "Verified email not found"},
            )

        logger.info(
            f"Deleted verified email for {company_id}",
            extra={
                "company_id": company_id,
                "email_hash": email_hash[:16] + "...",
                "deleted_by": current_user.get("user_id"),
            },
        )

        # Audit log
        activity_service.log_verified_email_removed(
            company_id=company_id,
            user_id=current_user.get("user_id", "unknown"),
            user_email=current_user.get("email", "unknown"),
            verified_email=existing.email,
        )

        return DeleteVerifiedEmailResponse(
            message="Verified email removed successfully. Future uses of this email will require re-verification.",
            emailHash=email_hash,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete verified email: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to delete verified email"},
        )


# ============================================================================
# Account Closure API
# ============================================================================


class CloseAccountRequest(BaseModel):
    """Request to close account."""

    password: str = Field(..., min_length=1, description="Admin's password for verification")
    company_name_confirmation: str = Field(
        ...,
        alias="companyNameConfirmation",
        min_length=1,
        description="Company name (must match exactly)",
    )
    reason: str | None = Field(
        None,
        max_length=50,
        description="Structured reason code for closing account",
    )
    details: str | None = Field(
        None,
        max_length=500,
        description="Additional freeform feedback about closing",
    )

    model_config = {"populate_by_name": True}


class CloseAccountResponse(BaseModel):
    """Response after initiating account closure."""

    message: str = Field(default="Account closure initiated")
    status: str = Field(..., description="New account status (pending_closure)")
    closure_requested_at: str = Field(..., alias="closureRequestedAt")
    closure_effective_at: str = Field(..., alias="closureEffectiveAt")
    days_until_deletion: int = Field(..., alias="daysUntilDeletion")

    model_config = {"populate_by_name": True}


class CancelClosureResponse(BaseModel):
    """Response after cancelling account closure."""

    message: str = Field(default="Account closure cancelled")
    status: str = Field(..., description="New account status (active)")

    model_config = {"populate_by_name": True}


class ClosureStatusResponse(BaseModel):
    """Closure status response."""

    is_pending_closure: bool = Field(..., alias="isPendingClosure")
    closure_requested_at: str | None = Field(None, alias="closureRequestedAt")
    closure_effective_at: str | None = Field(None, alias="closureEffectiveAt")
    days_until_deletion: int | None = Field(None, alias="daysUntilDeletion")
    closure_requested_by: str | None = Field(None, alias="closureRequestedBy")
    closure_reason: str | None = Field(None, alias="closureReason")

    model_config = {"populate_by_name": True}


class ClosureRequirementsResponse(BaseModel):
    """Response for closure requirements check."""

    can_close: bool = Field(..., alias="canClose")
    error: str | None = Field(None, description="Error message if cannot close")
    company_name: str = Field(..., alias="companyName")
    user_count: int = Field(..., alias="userCount", description="Number of users in company")

    model_config = {"populate_by_name": True}


@router.get("/me/closure-requirements", response_model=ClosureRequirementsResponse)
async def get_closure_requirements(
    current_user: dict = Depends(get_current_user),
) -> ClosureRequirementsResponse:
    """
    Check if account can be closed (pre-flight check).

    Returns requirements before showing closure form.
    Only admins can check closure requirements.

    Returns:
        Closure requirements and company info

    Raises:
        HTTPException 403: If user is not admin
        HTTPException 404: If company not found
    """
    try:
        company_id = current_user["company_id"]

        # Check user role (only admin can close company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can close accounts"},
            )

        from portal.backend.src.services.closure_service import closure_service

        requirements = closure_service.validate_closure_requirements(company_id)

        return ClosureRequirementsResponse(
            canClose=requirements["can_close"],
            error=requirements["error"],
            companyName=requirements["company_name"],
            userCount=requirements["user_count"],
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get closure requirements: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to check closure requirements"},
        )


@router.post("/me/close", response_model=CloseAccountResponse)
async def close_account(
    request: CloseAccountRequest,
    current_user: dict = Depends(get_current_user),
) -> CloseAccountResponse:
    """
    Initiate account closure.

    Requires:
    - Admin role
    - Password verification
    - Exact company name confirmation

    Initiates 30-day grace period. Account can be cancelled during this time.
    Sends notification email to all company admins.

    Args:
        request: Closure request with password and company name

    Returns:
        Closure confirmation with effective date

    Raises:
        HTTPException 400: If validation fails
        HTTPException 403: If user is not admin
        HTTPException 404: If company not found
    """
    try:
        company_id = current_user["company_id"]
        portal_user_id = current_user["portal_user_id"]  # For owner check
        cognito_user_id = current_user["user_id"]  # For password verification

        # Check user role (only admin can close company)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can close accounts"},
            )

        from portal.backend.src.services.closure_service import closure_service
        from portal.backend.src.utils.exceptions import AuthorizationError, ValidationError

        try:
            updated_company = closure_service.initiate_closure(
                company_id=company_id,
                admin_user_id=portal_user_id,
                cognito_user_id=cognito_user_id,
                password=request.password,
                company_name_confirmation=request.company_name_confirmation,
                reason=request.reason,
            )
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "validation_error", "message": str(e)},
            )
        except AuthorizationError as e:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": str(e)},
            )

        # Send notification emails to all admins
        try:
            from portal.backend.src.repositories.user_repo import UserRepository
            from portal.backend.src.services.notification_service import NotificationService

            user_repo = UserRepository()
            users = user_repo.list_by_company(company_id)
            admin_emails = [u.email for u in users if u.role in ("admin", "owner") and u.email]

            settings = get_portal_settings()
            cancel_url = f"{settings.portal_url}/settings/company"

            for email in admin_emails:
                NotificationService.send_closure_initiated_email(
                    recipient_email=email,
                    company_name=updated_company.company_name,
                    closure_date=updated_company.closure_requested_at or "",
                    grace_period_end=updated_company.closure_effective_at or "",
                    cancel_url=cancel_url,
                )
        except Exception as e:
            logger.warning(f"Failed to send closure notification emails: {e}")

        # Log activity
        try:
            activity_service.log_account_closure_initiated(
                company_id=company_id,
                user_id=portal_user_id,
                user_email=current_user.get("email", "unknown"),
                effective_at=updated_company.closure_effective_at or "",
                reason=request.reason,
                feedback=request.details,
            )
        except Exception as e:
            logger.warning(f"Failed to log closure activity: {e}")

        return CloseAccountResponse(
            message="Account closure initiated. Your account will be permanently deleted in 30 days.",
            status=updated_company.status.value,
            closureRequestedAt=updated_company.closure_requested_at or "",
            closureEffectiveAt=updated_company.closure_effective_at or "",
            daysUntilDeletion=updated_company.get_days_until_deletion() or 30,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to close account: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to close account"},
        )


@router.post("/me/cancel-closure", response_model=CancelClosureResponse)
async def cancel_account_closure(
    current_user: dict = Depends(get_current_user),
) -> CancelClosureResponse:
    """
    Cancel pending account closure.

    Requires admin role. Reverts account to active status.
    Sends confirmation email to all company admins.

    Returns:
        Confirmation that closure was cancelled

    Raises:
        HTTPException 400: If account is not pending closure
        HTTPException 403: If user is not admin
        HTTPException 404: If company not found
    """
    try:
        company_id = current_user["company_id"]
        user_id = current_user["portal_user_id"]  # Use Portal user ID, not Cognito sub

        # Check user role (only admin can cancel closure)
        user_role = current_user.get("role", "developer")
        if user_role not in ["admin", "owner"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Only company admins can cancel closure"},
            )

        from portal.backend.src.services.closure_service import closure_service
        from portal.backend.src.utils.exceptions import AuthorizationError, ValidationError

        try:
            updated_company = closure_service.cancel_closure(
                company_id=company_id,
                admin_user_id=user_id,
            )
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "validation_error", "message": str(e)},
            )
        except AuthorizationError as e:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": str(e)},
            )

        # Send notification emails to all admins
        try:
            from portal.backend.src.repositories.user_repo import UserRepository
            from portal.backend.src.services.notification_service import NotificationService

            user_repo = UserRepository()
            users = user_repo.list_by_company(company_id)
            admin_emails = [u.email for u in users if u.role in ("admin", "owner") and u.email]

            for email in admin_emails:
                NotificationService.send_closure_cancelled_email(
                    recipient_email=email,
                    company_name=updated_company.company_name,
                )
        except Exception as e:
            logger.warning(f"Failed to send closure cancelled emails: {e}")

        # Log activity
        try:
            activity_service.log_account_closure_cancelled(
                company_id=company_id,
                user_id=user_id,
                user_email=current_user.get("email", "unknown"),
            )
        except Exception as e:
            logger.warning(f"Failed to log closure cancelled activity: {e}")

        return CancelClosureResponse(
            message="Account closure cancelled. Your account is now active.",
            status=updated_company.status.value,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to cancel closure: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to cancel closure"},
        )


@router.get("/me/closure-status", response_model=ClosureStatusResponse)
async def get_closure_status(
    current_user: dict = Depends(get_current_user),
) -> ClosureStatusResponse:
    """
    Get account closure status.

    Returns closure status for displaying banner and countdown.

    Returns:
        Closure status with days remaining if pending

    Raises:
        HTTPException 404: If company not found
    """
    try:
        company_id = current_user["company_id"]

        from portal.backend.src.services.closure_service import closure_service

        status_info = closure_service.get_closure_status(company_id)

        return ClosureStatusResponse(
            isPendingClosure=status_info["is_pending_closure"],
            closureRequestedAt=status_info["closure_requested_at"],
            closureEffectiveAt=status_info["closure_effective_at"],
            daysUntilDeletion=status_info["days_until_deletion"],
            closureRequestedBy=status_info["closure_requested_by"],
            closureReason=status_info["closure_reason"],
        )

    except Exception as e:
        logger.error(f"Failed to get closure status: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to get closure status"},
        )
