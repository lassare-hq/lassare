"""
Email Settings API Endpoints

Email Connector (Feature 005)

Endpoints:
- GET /v1/settings/email - Get email configuration for company
- GET /v1/settings/email/domains - List custom domains
- POST /v1/settings/email/domains - Add custom domain
- GET /v1/settings/email/domains/{domain}/verify - Verify domain DNS
- DELETE /v1/settings/email/domains/{domain} - Remove custom domain
- POST /v1/settings/email/domains/{domain}/default - Set default domain

"""

import logging
import re
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.models.email_domain import DomainStatus, EmailDomain
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.email_domain_repo import EmailDomainRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.ses_domain_service import get_ses_domain_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings/email", tags=["Email Settings"])


# =============================================================================
# Request/Response Models
# =============================================================================


class AddDomainRequest(BaseModel):
    """Request to add a custom email domain."""

    domain: str = Field(
        ...,
        min_length=3,
        max_length=253,
        description="Domain name (e.g., 'acme.com')",
        examples=["acme.com", "example.org"],
    )
    from_prefix: str = Field(
        default="notifications",
        min_length=1,
        max_length=64,
        description="Email prefix (e.g., 'notifications' for notifications@acme.com)",
        examples=["notifications", "approvals", "noreply"],
    )

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, v: str) -> str:
        """Validate domain format."""
        v = v.lower().strip()

        # Basic domain validation
        domain_pattern = r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$"
        if not re.match(domain_pattern, v):
            raise ValueError("Invalid domain format")

        # Don't allow subdomains of lassare.com
        if v.endswith("lassare.com"):
            raise ValueError("Cannot add lassare.com subdomains")

        return v

    @field_validator("from_prefix")
    @classmethod
    def validate_prefix(cls, v: str) -> str:
        """Validate email prefix format."""
        v = v.lower().strip()

        # Only allow alphanumeric, dash, underscore, dot
        prefix_pattern = r"^[a-z0-9][a-z0-9._-]*[a-z0-9]$|^[a-z0-9]$"
        if not re.match(prefix_pattern, v):
            raise ValueError("Invalid prefix format. Use alphanumeric characters, dashes, underscores, or dots.")

        return v


class UpdateDomainRequest(BaseModel):
    """Request to update domain settings (e.g., from_prefix)."""

    from_prefix: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="New email prefix (e.g., 'approvals' for approvals@acme.com)",
        examples=["notifications", "approvals", "noreply"],
    )

    @field_validator("from_prefix")
    @classmethod
    def validate_prefix(cls, v: str) -> str:
        """Validate email prefix format."""
        v = v.lower().strip()
        prefix_pattern = r"^[a-z0-9][a-z0-9._-]*[a-z0-9]$|^[a-z0-9]$"
        if not re.match(prefix_pattern, v):
            raise ValueError("Invalid prefix format. Use alphanumeric characters, dashes, underscores, or dots.")
        return v


class DomainResponse(BaseModel):
    """Response with domain details."""

    domain: str
    status: str
    from_address: str
    is_default: bool
    created_at: str
    verified_at: str | None = None
    verification_error: str | None = None
    dns_records: dict | None = None

    @classmethod
    def from_model(cls, model: EmailDomain, include_dns: bool = False) -> "DomainResponse":
        """Create response from EmailDomain model."""
        response = cls(
            domain=model.domain,
            status=model.status.value,
            from_address=model.get_from_address(),
            is_default=model.is_default,
            created_at=model.created_at,
            verified_at=model.verified_at,
            verification_error=model.verification_error,
        )

        if include_dns and model.status in (DomainStatus.PENDING, DomainStatus.FAILED):
            response.dns_records = model.generate_dns_records()

        return response


class EmailConfigResponse(BaseModel):
    """Response with full email configuration."""

    default_domain: str = "lassare.com"
    default_from_address: str = "notifications@lassare.com"
    custom_domains: list[DomainResponse]
    has_custom_domain: bool


class DNSInstructionsResponse(BaseModel):
    """Response with DNS setup instructions."""

    domain: str
    spf_record: dict
    dkim_records: list[dict]
    verification_status: str
    instructions: str


class VerificationResponse(BaseModel):
    """Response from domain verification."""

    domain: str
    status: str
    spf_valid: bool
    dkim_valid: bool
    spf_error: str | None = None
    dkim_error: str | None = None
    message: str


# =============================================================================
# Dependencies
# =============================================================================


# Module-level singletons (reuse boto3 resources across requests)
_email_domain_repo = EmailDomainRepository()
_company_repo = CompanyRepository()


def get_email_domain_repo() -> EmailDomainRepository:
    """Dependency injection for email domain repository."""
    return _email_domain_repo


def get_company_repo() -> CompanyRepository:
    """Dependency injection for company repository."""
    return _company_repo


# =============================================================================
# Endpoints
# =============================================================================


@router.get(
    "",
    response_model=EmailConfigResponse,
    summary="Get email configuration",
    description="Get the email sending configuration for the company, including custom domains.",
)
async def get_email_config(
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> EmailConfigResponse:
    """Get email configuration for the company."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Get custom domains
    domains = domain_repo.list_by_company(company_id)
    verified_domains = [d for d in domains if d.status == DomainStatus.VERIFIED]

    # Determine default domain
    default_domain = "lassare.com"
    default_from = "notifications@lassare.com"

    custom_default = domain_repo.get_default_domain(company_id)
    if custom_default:
        default_domain = custom_default.domain
        default_from = custom_default.get_from_address()

    return EmailConfigResponse(
        default_domain=default_domain,
        default_from_address=default_from,
        custom_domains=[DomainResponse.from_model(d, include_dns=True) for d in domains],
        has_custom_domain=len(verified_domains) > 0,
    )


@router.get(
    "/domains",
    response_model=list[DomainResponse],
    summary="List custom domains",
    description="List all custom email domains configured for the company.",
)
async def list_domains(
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> list[DomainResponse]:
    """List custom email domains for the company."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    domains = domain_repo.list_by_company(company_id)
    return [DomainResponse.from_model(d, include_dns=True) for d in domains]


@router.post(
    "/domains",
    response_model=DomainResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add custom domain",
    description="Add a custom email domain. Returns DNS records that must be configured.",
)
async def add_domain(
    request: AddDomainRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> DomainResponse:
    """
    Add a custom email domain.

    This creates the domain record and initiates SES verification.
    The customer must then add the required DNS records and call
    the verify endpoint.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Check if domain already exists
    existing = domain_repo.get(company_id, request.domain)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Domain {request.domain} is already configured",
        )

    # Create SES domain identity
    ses_service = get_ses_domain_service()
    try:
        ses_result = ses_service.create_domain_identity(request.domain)
        dkim_tokens = ses_result.get("dkim_tokens", [])
    except Exception as e:
        logger.error(f"Failed to create SES identity for {request.domain}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to initialize domain verification",
        ) from e

    # Create domain record
    try:
        email_domain = domain_repo.create(
            company_id=company_id,
            domain=request.domain,
            from_prefix=request.from_prefix,
            created_by=user_id,
        )

        # Store DKIM records info (for DNS instructions)
        if dkim_tokens:
            dkim_records = ses_service.get_dkim_dns_records(request.domain, dkim_tokens)
            # Store first DKIM token for reference
            email_domain.dkim_record = f"CNAME records required: {len(dkim_records)}"
            domain_repo.update(email_domain)

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        ) from e

    logger.info(
        f"Added custom email domain {request.domain}",
        extra={
            "company_id": company_id,
            "domain": request.domain,
            "user_id": user_id,
        },
    )

    # Audit log
    user_email = current_user.get("email", "")
    activity_service.log_email_domain_added(
        company_id=company_id,
        user_id=user_id or "",
        user_email=user_email,
        domain=request.domain,
        from_prefix=request.from_prefix,
    )

    return DomainResponse.from_model(email_domain, include_dns=True)


@router.get(
    "/domains/{domain}/verify",
    response_model=VerificationResponse,
    summary="Verify domain DNS",
    description="Verify that DNS records are correctly configured for a domain.",
)
async def verify_domain(
    domain: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
    company_repo: Annotated[CompanyRepository, Depends(get_company_repo)],
) -> VerificationResponse:
    """
    Verify domain DNS records.

    Checks SPF and DKIM records, updates domain status,
    and enables the domain for sending if verification passes.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Get company
    company = company_repo.get_by_id(company_id)
    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )

    # Get domain record
    domain_lower = domain.lower()
    email_domain = domain_repo.get(company_id, domain_lower)
    if not email_domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain {domain} not found",
        )

    # Check SES verification status
    ses_service = get_ses_domain_service()
    ses_status = ses_service.get_domain_identity_status(domain_lower)

    ses_verified = ses_status["verification_status"] == "Success"
    dkim_verified = ses_status["dkim_status"] == "Success"

    # Update domain record with timestamp
    email_domain.last_verification_attempt = datetime.now(UTC).isoformat()

    if ses_verified and dkim_verified:
        # Domain is fully verified
        identity_arn = ses_service.get_identity_arn(domain_lower)
        email_domain.mark_verified(identity_arn)
        domain_repo.update(email_domain)

        logger.info(f"Domain {domain} verified successfully for company {company_id}")

        # Audit log
        user_email = current_user.get("email", "")
        user_id = current_user.get("user_id", "")
        activity_service.log_email_domain_verified(
            company_id=company_id,
            user_id=user_id,
            user_email=user_email,
            domain=domain_lower,
        )

        return VerificationResponse(
            domain=domain_lower,
            status="verified",
            spf_valid=True,
            dkim_valid=True,
            message="Domain verified successfully! You can now send emails from this domain.",
        )
    else:
        # Verification incomplete - provide details
        errors = []
        if not ses_verified:
            errors.append(f"Domain verification: {ses_status['verification_status']}")
        if not dkim_verified:
            errors.append(f"DKIM verification: {ses_status['dkim_status']}")

        error_message = "; ".join(errors)
        email_domain.mark_failed(error_message)
        domain_repo.update(email_domain)

        return VerificationResponse(
            domain=domain_lower,
            status="pending",
            spf_valid=ses_verified,
            dkim_valid=dkim_verified,
            spf_error=None if ses_verified else f"Status: {ses_status['verification_status']}",
            dkim_error=None if dkim_verified else f"Status: {ses_status['dkim_status']}",
            message="DNS verification incomplete. Please ensure all DNS records are configured and allow time for propagation.",
        )


@router.get(
    "/domains/{domain}/dns",
    response_model=DNSInstructionsResponse,
    summary="Get DNS instructions",
    description="Get detailed DNS setup instructions for a domain.",
)
async def get_dns_instructions(
    domain: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> DNSInstructionsResponse:
    """Get DNS setup instructions for a domain."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Get domain record
    domain_lower = domain.lower()
    email_domain = domain_repo.get(company_id, domain_lower)
    if not email_domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain {domain} not found",
        )

    # Get DKIM tokens from SES
    ses_service = get_ses_domain_service()
    ses_status = ses_service.get_domain_identity_status(domain_lower)
    dkim_tokens = ses_status.get("dkim_tokens", [])

    # Build DNS instructions
    spf_record = {
        "type": "TXT",
        "host": domain_lower,
        "value": "v=spf1 include:amazonses.com ~all",
    }

    dkim_records = []
    if dkim_tokens:
        dkim_records = ses_service.get_dkim_dns_records(domain_lower, dkim_tokens)

    instructions = f"""
To verify {domain_lower}, add the following DNS records:

1. SPF Record (TXT)
   Host: {domain_lower}
   Value: v=spf1 include:amazonses.com ~all

2. DKIM Records (CNAME)
   {"   ".join([f"   - {r['host']} → {r['value']}" for r in dkim_records]) if dkim_records else "   (Check SES console for DKIM tokens)"}

After adding records, DNS propagation may take up to 72 hours.
Click 'Verify' to check the current status.
""".strip()

    return DNSInstructionsResponse(
        domain=domain_lower,
        spf_record=spf_record,
        dkim_records=dkim_records,
        verification_status=email_domain.status.value,
        instructions=instructions,
    )


@router.delete(
    "/domains/{domain}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove custom domain",
    description="Remove a custom email domain from the company.",
)
async def delete_domain(
    domain: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> None:
    """Remove a custom email domain."""
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    domain_lower = domain.lower()

    # Check if domain exists
    email_domain = domain_repo.get(company_id, domain_lower)
    if not email_domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain {domain} not found",
        )

    # Delete from SES
    ses_service = get_ses_domain_service()
    try:
        ses_service.delete_domain_identity(domain_lower)
    except Exception as e:
        logger.warning(f"Failed to delete SES identity for {domain}: {e}")
        # Continue anyway - domain record should be deleted

    # Delete from DynamoDB
    domain_repo.delete(company_id, domain_lower)

    logger.info(
        f"Deleted custom email domain {domain}",
        extra={
            "company_id": company_id,
            "domain": domain,
            "user_id": user_id,
        },
    )

    # Audit log
    user_email = current_user.get("email", "")
    activity_service.log_email_domain_removed(
        company_id=company_id,
        user_id=user_id or "",
        user_email=user_email,
        domain=domain_lower,
    )


@router.patch(
    "/domains/{domain}",
    response_model=DomainResponse,
    summary="Update domain settings",
    description="Update a custom email domain's settings (e.g., from_prefix). Does not require DNS re-verification.",
)
async def update_domain(
    domain: str,
    request: UpdateDomainRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
) -> DomainResponse:
    """Update a custom email domain's from_prefix."""
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    domain_lower = domain.lower()

    # Check if domain exists
    email_domain = domain_repo.get(company_id, domain_lower)
    if not email_domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Domain {domain} not found",
        )

    # Update from_prefix
    old_prefix = email_domain.from_prefix
    email_domain.from_prefix = request.from_prefix
    domain_repo.update(email_domain)

    logger.info(
        f"Updated custom email domain {domain}",
        extra={
            "company_id": company_id,
            "domain": domain,
            "from_prefix": request.from_prefix,
            "user_id": user_id,
        },
    )

    # Audit log
    user_email = current_user.get("email", "")
    activity_service.log_email_domain_updated(
        company_id=company_id,
        user_id=user_id or "",
        user_email=user_email,
        domain=domain_lower,
        old_prefix=old_prefix,
        new_prefix=request.from_prefix,
    )

    return DomainResponse(
        domain=email_domain.domain,
        status=email_domain.status.value,
        from_address=email_domain.get_from_address(),
        is_default=email_domain.is_default,
        created_at=email_domain.created_at or "",
        verified_at=email_domain.verified_at,
        verification_error=email_domain.verification_error,
    )


@router.post(
    "/domains/{domain}/default",
    response_model=DomainResponse,
    summary="Set default domain",
    description="Set a verified custom domain as the default for sending.",
)
async def set_default_domain(
    domain: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
    company_repo: Annotated[CompanyRepository, Depends(get_company_repo)],
) -> DomainResponse:
    """Set a custom domain as the default for sending."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Get company
    company = company_repo.get_by_id(company_id)
    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )

    domain_lower = domain.lower()

    try:
        updated_domain = domain_repo.set_default(company_id, domain_lower)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e

    logger.info(f"Set {domain} as default email domain for company {company_id}")

    # Audit log
    user_id = current_user.get("user_id", "")
    user_email = current_user.get("email", "")
    activity_service.log_email_domain_default_set(
        company_id=company_id,
        user_id=user_id,
        user_email=user_email,
        domain=domain_lower,
        from_address=updated_domain.get_from_address(),
    )

    return DomainResponse.from_model(updated_domain)


@router.post(
    "/domains/clear-default",
    status_code=status.HTTP_200_OK,
    summary="Clear default domain",
    description="Clear the default custom domain and revert to lassare.com for sending.",
)
async def clear_default_domain(
    current_user: Annotated[dict, Depends(get_current_user)],
    domain_repo: Annotated[EmailDomainRepository, Depends(get_email_domain_repo)],
    company_repo: Annotated[CompanyRepository, Depends(get_company_repo)],
) -> dict:
    """Clear the default custom domain, reverting to lassare.com."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Get company
    company = company_repo.get_by_id(company_id)
    if not company:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found",
        )

    # Find and unset current default
    domains = domain_repo.list_by_company(company_id)
    for d in domains:
        if d.is_default:
            d.is_default = False
            domain_repo.update(d)
            logger.info(f"Cleared default domain {d.domain} for company {company_id}")

    # Audit log
    user_id = current_user.get("user_id", "")
    user_email = current_user.get("email", "")
    activity_service.log_email_domain_default_cleared(
        company_id=company_id,
        user_id=user_id,
        user_email=user_email,
    )

    return {
        "message": "Default domain cleared. Emails will now be sent from notifications@lassare.com",
        "from_address": "notifications@lassare.com",
    }
