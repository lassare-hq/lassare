"""
DNS Verification Service

DNS verification for custom email sending domains.

Verifies SPF and DKIM records are correctly configured before enabling
custom domain email sending via AWS SES.

Feature 005, Phase 16: Email Connector
"""

import logging
from dataclasses import dataclass

import dns.resolver
from dns.exception import DNSException

logger = logging.getLogger(__name__)

# Expected SPF include
EXPECTED_SPF_INCLUDE = "include:amazonses.com"

# DKIM selector used by Lassare
DKIM_SELECTOR = "lassare"


@dataclass
class DNSVerificationResult:
    """Result of DNS verification check."""

    success: bool
    spf_valid: bool
    dkim_valid: bool
    spf_error: str | None = None
    dkim_error: str | None = None
    spf_record_found: str | None = None
    dkim_record_found: str | None = None

    @property
    def error_message(self) -> str | None:
        """Get combined error message if verification failed."""
        if self.success:
            return None
        errors = []
        if self.spf_error:
            errors.append(f"SPF: {self.spf_error}")
        if self.dkim_error:
            errors.append(f"DKIM: {self.dkim_error}")
        return "; ".join(errors) if errors else "Verification failed"


class DNSVerificationService:
    """Service for verifying DNS records for custom email domains."""

    def __init__(self, timeout: float = 5.0):
        """
        Initialize DNS verification service.

        Args:
            timeout: DNS query timeout in seconds
        """
        self.timeout = timeout
        self.resolver = dns.resolver.Resolver()
        self.resolver.timeout = timeout
        self.resolver.lifetime = timeout

    def verify_domain(self, domain: str, expected_dkim_value: str | None = None) -> DNSVerificationResult:
        """
        Verify both SPF and DKIM records for a domain.

        Args:
            domain: Domain to verify (e.g., 'acme.com')
            expected_dkim_value: Expected DKIM public key value (if available)

        Returns:
            DNSVerificationResult with details of each check
        """
        spf_valid, spf_error, spf_found = self._verify_spf(domain)
        dkim_valid, dkim_error, dkim_found = self._verify_dkim(domain, expected_dkim_value)

        return DNSVerificationResult(
            success=spf_valid and dkim_valid,
            spf_valid=spf_valid,
            dkim_valid=dkim_valid,
            spf_error=spf_error,
            dkim_error=dkim_error,
            spf_record_found=spf_found,
            dkim_record_found=dkim_found,
        )

    def _verify_spf(self, domain: str) -> tuple[bool, str | None, str | None]:
        """
        Verify SPF record includes amazonses.com.

        Args:
            domain: Domain to check

        Returns:
            Tuple of (is_valid, error_message, record_found)
        """
        try:
            answers = self.resolver.resolve(domain, "TXT")

            for rdata in answers:
                txt_value = rdata.to_text().strip('"')

                # Check if this is an SPF record
                if txt_value.startswith("v=spf1"):
                    if EXPECTED_SPF_INCLUDE in txt_value:
                        logger.info(f"SPF verification passed for {domain}")
                        return True, None, txt_value
                    else:
                        return (
                            False,
                            f"SPF record found but missing {EXPECTED_SPF_INCLUDE}",
                            txt_value,
                        )

            return False, "No SPF record found", None

        except dns.resolver.NXDOMAIN:
            return False, f"Domain {domain} does not exist", None
        except dns.resolver.NoAnswer:
            return False, "No TXT records found for domain", None
        except dns.resolver.NoNameservers:
            return False, "No DNS servers available for domain", None
        except DNSException as e:
            logger.warning(f"DNS error checking SPF for {domain}: {e}")
            return False, f"DNS lookup failed: {str(e)}", None

    def _verify_dkim(
        self, domain: str, expected_value: str | None = None
    ) -> tuple[bool, str | None, str | None]:
        """
        Verify DKIM record exists at lassare._domainkey.{domain}.

        Args:
            domain: Domain to check
            expected_value: Expected DKIM public key value (optional)

        Returns:
            Tuple of (is_valid, error_message, record_found)
        """
        dkim_host = f"{DKIM_SELECTOR}._domainkey.{domain}"

        try:
            answers = self.resolver.resolve(dkim_host, "TXT")

            for rdata in answers:
                txt_value = rdata.to_text().strip('"')

                # Basic validation: should contain DKIM-related content
                if "v=DKIM1" in txt_value or "p=" in txt_value:
                    # If we have an expected value, verify it matches
                    if expected_value and expected_value not in txt_value:
                        return (
                            False,
                            "DKIM record found but public key doesn't match",
                            txt_value,
                        )

                    logger.info(f"DKIM verification passed for {domain}")
                    return True, None, txt_value

            return False, f"No valid DKIM record found at {dkim_host}", None

        except dns.resolver.NXDOMAIN:
            return False, f"DKIM record not found at {dkim_host}", None
        except dns.resolver.NoAnswer:
            return False, f"No TXT record found at {dkim_host}", None
        except dns.resolver.NoNameservers:
            return False, "No DNS servers available", None
        except DNSException as e:
            logger.warning(f"DNS error checking DKIM for {domain}: {e}")
            return False, f"DNS lookup failed: {str(e)}", None

    def check_spf_only(self, domain: str) -> tuple[bool, str | None]:
        """
        Quick check for SPF record only.

        Args:
            domain: Domain to check

        Returns:
            Tuple of (is_valid, error_message)
        """
        is_valid, error, _ = self._verify_spf(domain)
        return is_valid, error

    def check_dkim_only(self, domain: str) -> tuple[bool, str | None]:
        """
        Quick check for DKIM record only.

        Args:
            domain: Domain to check

        Returns:
            Tuple of (is_valid, error_message)
        """
        is_valid, error, _ = self._verify_dkim(domain)
        return is_valid, error

    def get_dns_instructions(self, domain: str) -> dict[str, dict[str, str]]:
        """
        Get DNS record instructions for a domain.

        Args:
            domain: Domain name

        Returns:
            Dict with SPF and DKIM record instructions
        """
        return {
            "spf": {
                "type": "TXT",
                "host": domain,
                "value": "v=spf1 include:amazonses.com ~all",
                "description": "SPF record to authorize Amazon SES to send email on your behalf",
            },
            "dkim": {
                "type": "TXT",
                "host": f"{DKIM_SELECTOR}._domainkey.{domain}",
                "value": "(Provided after verification begins - check SES console)",
                "description": "DKIM record for email signing verification",
            },
        }


# Singleton instance
_dns_service: DNSVerificationService | None = None


def get_dns_verification_service() -> DNSVerificationService:
    """Get singleton DNS verification service instance."""
    global _dns_service
    if _dns_service is None:
        _dns_service = DNSVerificationService()
    return _dns_service
