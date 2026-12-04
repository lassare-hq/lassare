"""
Public API Endpoints (No Authentication Required)

Endpoints for marketing site and public consumption:
- POST /api/public/demo-request: Submit demo request form
"""

import json
import logging
import os
import urllib.parse
import urllib.request

import boto3
from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public", tags=["Public"])


# ============================================================================
# Demo Request Models
# ============================================================================


class DemoRequestBody(BaseModel):
    """Request body for demo request form."""

    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    company: str = Field(..., min_length=1, max_length=100)
    company_size: str = Field(default="", alias="companySize", max_length=50)
    use_case: str = Field(default="", alias="useCase", max_length=2000)
    turnstile_token: str = Field(default="", alias="turnstileToken")

    model_config = {"populate_by_name": True}


class DemoRequestResponse(BaseModel):
    """Response for demo request form."""

    success: bool
    message: str


# ============================================================================
# Demo Request Helpers
# ============================================================================


def _get_turnstile_secret() -> str | None:
    """Fetch Turnstile secret from Secrets Manager."""
    secret_arn = os.environ.get("TURNSTILE_SECRET_KEY_ARN")
    if not secret_arn:
        return None
    try:
        client = boto3.client("secretsmanager")
        response = client.get_secret_value(SecretId=secret_arn)
        return response["SecretString"]
    except Exception as e:
        logger.error(f"Failed to fetch Turnstile secret: {e}")
        return None


def _verify_turnstile(token: str, ip: str | None = None) -> bool:
    """Verify Cloudflare Turnstile token."""
    secret_key = _get_turnstile_secret()
    if not secret_key:
        logger.warning("TURNSTILE_SECRET_KEY_ARN not set, skipping verification")
        return True

    data = {
        "secret": secret_key,
        "response": token,
    }
    if ip:
        data["remoteip"] = ip

    req = urllib.request.Request(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
        data=urllib.parse.urlencode(data).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
            return result.get("success", False)
    except Exception as e:
        logger.error(f"Turnstile verification error: {e}")
        return False


def _send_demo_email(name: str, email: str, company: str, company_size: str, use_case: str) -> bool:
    """Send demo request email via AWS SES."""
    region = os.environ.get("AWS_REGION", "us-east-1")
    recipient = "hello@lassare.com"
    sender = "Lassare Website <website@lassare.com>"

    ses_client = boto3.client("ses", region_name=region)

    html_body = f"""
    <h2>New Website Inquiry</h2>
    <p><strong>Name:</strong> {name}</p>
    <p><strong>Email:</strong> {email}</p>
    <p><strong>Company:</strong> {company}</p>
    <p><strong>Company Size:</strong> {company_size or '(not provided)'}</p>
    <p><strong>Use Case:</strong></p>
    <p>{use_case or '(not provided)'}</p>
    <hr>
    <p><em>Submitted via lassare.com</em></p>
    """

    try:
        response = ses_client.send_email(
            Source=sender,
            Destination={"ToAddresses": [recipient]},
            Message={
                "Subject": {"Data": f"Website Inquiry from {company}", "Charset": "UTF-8"},
                "Body": {"Html": {"Data": html_body, "Charset": "UTF-8"}},
            },
            ReplyToAddresses=[email],
        )
        logger.info(f"Demo request email sent: {response['MessageId']}")
        return True
    except ClientError as e:
        logger.error(f"SES send error: {e.response['Error']['Message']}")
        return False


# ============================================================================
# POST /api/public/demo-request - Submit Demo Request (No Auth)
# ============================================================================


@router.post("/demo-request", response_model=DemoRequestResponse)
async def submit_demo_request(
    body: DemoRequestBody,
    request: Request,
) -> DemoRequestResponse:
    """
    Submit a demo request from the marketing website.

    No authentication required.
    Verifies Cloudflare Turnstile and sends email via SES.
    """
    # Get client IP for Turnstile verification
    client_ip = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    if not client_ip:
        client_ip = request.client.host if request.client else None

    # Verify Turnstile token
    if not _verify_turnstile(body.turnstile_token, client_ip):
        raise HTTPException(status_code=400, detail="Verification failed. Please try again.")

    # Send email
    if not _send_demo_email(body.name, body.email, body.company, body.company_size, body.use_case):
        raise HTTPException(status_code=500, detail="Failed to submit request. Please try again.")

    return DemoRequestResponse(
        success=True,
        message="Thanks! We'll be in touch within 48 hours.",
    )
