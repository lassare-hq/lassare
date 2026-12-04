"""
SES Domain Identity Service

Create and manage SES identities for verified custom domains.

Handles:
- Creating SES domain identities
- Configuring DKIM signing
- Getting DKIM tokens for DNS setup
- Verifying domain identity status

Feature 005, Phase 16: Email Connector
"""

import logging
import os

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)


class SESDomainService:
    """Service for managing AWS SES domain identities."""

    def __init__(self, region: str | None = None):
        """
        Initialize SES domain service.

        Args:
            region: AWS region (defaults to SES_REGION env var or us-east-1)
        """
        # Use SES_REGION (us-east-1 where SES is configured with production access)
        self.region = region or os.getenv("SES_REGION", "us-east-1")
        self.ses_client = boto3.client("ses", region_name=self.region)

    def create_domain_identity(self, domain: str) -> dict:
        """
        Create a new SES domain identity.

        This initiates the domain verification process. After calling this,
        the customer needs to add the DKIM CNAME records to their DNS.

        Args:
            domain: Domain name (e.g., 'acme.com')

        Returns:
            Dict with:
            - domain: Domain name
            - dkim_tokens: List of DKIM tokens for DNS setup
            - verification_status: Current status
        """
        try:
            # Verify the domain identity
            self.ses_client.verify_domain_identity(Domain=domain)

            # Enable DKIM for the domain
            dkim_response = self.ses_client.verify_domain_dkim(Domain=domain)
            dkim_tokens = dkim_response.get("DkimTokens", [])

            logger.info(
                f"Created SES domain identity for {domain}",
                extra={"domain": domain, "dkim_tokens_count": len(dkim_tokens)},
            )

            return {
                "domain": domain,
                "dkim_tokens": dkim_tokens,
                "verification_status": "pending",
            }

        except ClientError as e:
            logger.error(f"Failed to create SES domain identity for {domain}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create SES domain identity: {e}") from e

    def get_domain_identity_status(self, domain: str) -> dict:
        """
        Get the verification status of a domain identity.

        Args:
            domain: Domain name

        Returns:
            Dict with:
            - domain: Domain name
            - verification_status: 'Pending', 'Success', 'Failed', 'TemporaryFailure', 'NotStarted'
            - dkim_status: 'Pending', 'Success', 'Failed', 'TemporaryFailure', 'NotStarted'
            - dkim_tokens: List of DKIM tokens (if available)
        """
        try:
            # Get identity verification attributes
            identity_response = self.ses_client.get_identity_verification_attributes(
                Identities=[domain]
            )

            identity_attrs = identity_response.get("VerificationAttributes", {}).get(domain, {})
            verification_status = identity_attrs.get("VerificationStatus", "NotStarted")

            # Get DKIM attributes
            dkim_response = self.ses_client.get_identity_dkim_attributes(
                Identities=[domain]
            )

            dkim_attrs = dkim_response.get("DkimAttributes", {}).get(domain, {})
            dkim_status = "Success" if dkim_attrs.get("DkimVerificationStatus") == "Success" else dkim_attrs.get("DkimVerificationStatus", "NotStarted")
            dkim_tokens = dkim_attrs.get("DkimTokens", [])

            return {
                "domain": domain,
                "verification_status": verification_status,
                "dkim_status": dkim_status,
                "dkim_enabled": dkim_attrs.get("DkimEnabled", False),
                "dkim_tokens": dkim_tokens,
            }

        except ClientError as e:
            logger.error(f"Failed to get SES domain status for {domain}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get SES domain status: {e}") from e

    def is_domain_verified(self, domain: str) -> bool:
        """
        Check if a domain is fully verified in SES.

        Both domain verification and DKIM must be successful.

        Args:
            domain: Domain name

        Returns:
            True if domain is fully verified, False otherwise
        """
        try:
            status = self.get_domain_identity_status(domain)
            return (
                status["verification_status"] == "Success"
                and status["dkim_status"] == "Success"
            )
        except Exception:
            return False

    def delete_domain_identity(self, domain: str) -> bool:
        """
        Delete a domain identity from SES.

        Args:
            domain: Domain name

        Returns:
            True if deleted, False if not found
        """
        try:
            self.ses_client.delete_identity(Identity=domain)
            logger.info(f"Deleted SES domain identity for {domain}")
            return True

        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code == "IdentityNotFound":
                return False
            logger.error(f"Failed to delete SES domain identity for {domain}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to delete SES domain identity: {e}") from e

    def get_dkim_dns_records(self, domain: str, dkim_tokens: list[str]) -> list[dict]:
        """
        Generate DNS CNAME records for DKIM setup.

        SES uses CNAME records for DKIM, not TXT records.
        Each token generates a CNAME record.

        Args:
            domain: Domain name
            dkim_tokens: List of DKIM tokens from SES

        Returns:
            List of DNS record dicts with host, type, value
        """
        records = []
        for token in dkim_tokens:
            records.append({
                "type": "CNAME",
                "host": f"{token}._domainkey.{domain}",
                "value": f"{token}.dkim.amazonses.com",
                "description": f"DKIM signing record {len(records) + 1} of {len(dkim_tokens)}",
            })
        return records

    def enable_dkim_signing(self, domain: str) -> bool:
        """
        Enable DKIM signing for a verified domain.

        Args:
            domain: Domain name

        Returns:
            True if enabled, False if failed
        """
        try:
            self.ses_client.set_identity_dkim_enabled(
                Identity=domain,
                DkimEnabled=True,
            )
            logger.info(f"Enabled DKIM signing for {domain}")
            return True

        except ClientError as e:
            logger.error(f"Failed to enable DKIM for {domain}: {e}", exc_info=True)
            return False

    def get_identity_arn(self, domain: str) -> str:
        """
        Get the ARN for a domain identity.

        Args:
            domain: Domain name

        Returns:
            SES identity ARN
        """
        account_id = boto3.client("sts").get_caller_identity()["Account"]
        return f"arn:aws:ses:{self.region}:{account_id}:identity/{domain}"


# Singleton instance
_ses_service: SESDomainService | None = None


def get_ses_domain_service() -> SESDomainService:
    """Get singleton SES domain service instance."""
    global _ses_service
    if _ses_service is None:
        _ses_service = SESDomainService()
    return _ses_service
