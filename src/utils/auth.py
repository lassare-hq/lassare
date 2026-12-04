"""
JWT Authentication and Authorization Utilities

Provides JWT token generation, validation, and company_id claim verification for
multi-tenancy isolation. Supports both Cognito JWT tokens and internal JWT tokens
for email approval links.

 Reference: data-model.md (Multi-Tenancy)
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
import jwt
from jwt import PyJWTError

from src.utils.config import get_settings
from src.utils.exceptions import AuthenticationError, ForbiddenError

logger = logging.getLogger(__name__)


class JWTManager:
    """
    Manages JWT token creation and validation.

    Supports:
    - Internal JWT tokens (for email approval links)
    - Cognito JWT token validation
    - company_id claim verification for multi-tenancy
    """

    def __init__(self) -> None:
        """Initialize JWT manager with secrets from AWS Secrets Manager."""
        self.settings = get_settings()
        self._secrets_client = boto3.client("secretsmanager", region_name=self.settings.aws_region)
        self._jwt_secret: str | None = None

    def _get_jwt_secret(self) -> str:
        """
        Get JWT signing secret from AWS Secrets Manager.

        Caches the secret in memory after first retrieval.

        Returns:
            JWT signing secret string

        Raises:
            AuthenticationError: If secret cannot be retrieved
        """
        if self._jwt_secret:
            return self._jwt_secret

        try:
            response = self._secrets_client.get_secret_value(SecretId=self.settings.jwt_secret_name)
            self._jwt_secret = response["SecretString"]
            logger.info(f"Retrieved JWT secret from {self.settings.jwt_secret_name}")
            return self._jwt_secret

        except Exception as e:
            logger.error(f"Failed to retrieve JWT secret: {e}")
            raise AuthenticationError("Failed to retrieve JWT signing secret") from e

    def create_token(
        self,
        subject: str,
        company_id: str,
        additional_claims: dict[str, Any] | None = None,
        expires_delta: timedelta | None = None,
    ) -> str:
        """
        Create a new JWT token.

        Used for email approval links (POST /v1/decisions/{request_id}/decide via email).

        Args:
            subject: Token subject (e.g., request_id, user_id)
            company_id: Company ID for multi-tenancy isolation (REQUIRED)
            additional_claims: Additional claims to include in token (optional)
            expires_delta: Token expiration time (default: from settings)

        Returns:
            Encoded JWT token string

        Example:
            token = jwt_manager.create_token(
                subject="req-12345",
                company_id="acme-corp",
                additional_claims={"action": "approve"}
            )
        """
        if not company_id:
            raise ValueError("company_id is required for JWT token creation")

        # Calculate expiration
        if expires_delta:
            expire = datetime.now(UTC) + expires_delta
        else:
            expire = datetime.now(UTC) + timedelta(hours=self.settings.jwt_expiry_hours)

        # Build claims
        claims = {
            "sub": subject,
            "company_id": company_id,  # CRITICAL: Multi-tenancy claim
            "iat": datetime.now(UTC),
            "exp": expire,
            "iss": "lassare-gateway",
        }

        # Add additional claims
        if additional_claims:
            claims.update(additional_claims)

        # Encode token
        secret = self._get_jwt_secret()
        token = jwt.encode(claims, secret, algorithm=self.settings.jwt_algorithm)

        logger.info(f"Created JWT token for subject={subject}, company_id={company_id}")

        return token

    def verify_token(self, token: str) -> dict[str, Any]:
        """
        Verify and decode JWT token.

        Validates:
        - Token signature (using JWT secret)
        - Token expiration
        - Required claims presence (sub, company_id)

        Args:
            token: Encoded JWT token string

        Returns:
            Decoded token claims dictionary

        Raises:
            AuthenticationError: If token is invalid, expired, or missing required claims
        """
        try:
            secret = self._get_jwt_secret()

            # Decode and validate token
            payload = jwt.decode(
                token,
                secret,
                algorithms=[self.settings.jwt_algorithm],
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                    "require": ["sub", "company_id", "exp", "iat"],
                },
            )

            # Validate company_id claim exists
            if not payload.get("company_id"):
                raise AuthenticationError("Token missing required company_id claim")

            logger.debug(f"JWT token verified for subject={payload.get('sub')}")

            return payload

        except jwt.ExpiredSignatureError:
            logger.warning("JWT token expired")
            raise AuthenticationError("Token has expired") from None
        except jwt.InvalidTokenError as e:
            logger.warning(f"Invalid JWT token: {e}")
            raise AuthenticationError(f"Invalid token: {str(e)}") from e
        except PyJWTError as e:
            logger.error(f"JWT verification error: {e}")
            raise AuthenticationError("Token verification failed") from e

    def validate_company_access(self, token_company_id: str, resource_company_id: str) -> None:
        """
        Validate that token company_id matches resource company_id.

        This is CRITICAL for multi-tenancy isolation. All API endpoints MUST call
        this method to prevent cross-tenant access.

        Args:
            token_company_id: company_id from JWT token claims
            resource_company_id: company_id of the resource being accessed

        Raises:
            ForbiddenError: If company_ids don't match (cross-tenant access attempt)

        Example:
            # In API endpoint
            claims = jwt_manager.verify_token(token)
            jwt_manager.validate_company_access(
                token_company_id=claims["company_id"],
                resource_company_id=decision_request.company_id
            )
        """
        if token_company_id != resource_company_id:
            logger.warning(f"Cross-tenant access attempt: token={token_company_id}, resource={resource_company_id}")
            raise ForbiddenError(
                f"Access denied: resource belongs to different company (token={token_company_id}, "
                f"resource={resource_company_id})"
            )

        logger.debug(f"Company access validated: {token_company_id}")


class CognitoTokenValidator:
    """
    Validates Cognito JWT tokens from AWS Cognito.

    Used for user authentication via Cognito User Pools (Phase 3+).
    For MVP (Phase 1-2), primarily using internal JWT tokens for email links.
    """

    def __init__(self, user_pool_id: str, region: str) -> None:
        """
        Initialize Cognito token validator.

        Args:
            user_pool_id: AWS Cognito User Pool ID
            region: AWS region
        """
        self.user_pool_id = user_pool_id
        self.region = region
        self.jwks_url = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}/.well-known/jwks.json"
        self._jwks_client = None

    def verify_cognito_token(self, token: str) -> dict[str, Any]:
        """
        Verify Cognito JWT token.

        Validates:
        - Token signature (using Cognito JWKS)
        - Token expiration
        - Issuer matches Cognito User Pool
        - Token type (access or id token)

        Args:
            token: Cognito JWT token

        Returns:
            Decoded token claims

        Raises:
            AuthenticationError: If token is invalid

        Note:
            This requires python-jose[cryptography] for JWKS validation.
            Implementation deferred to Phase 3 (full Cognito integration).
        """
        # TODO: Implement full Cognito token validation in Phase 3
        # For now, raise error since Cognito integration is Phase 3+
        raise NotImplementedError("Cognito token validation is planned for Phase 3")


# ========================================================================
# Helper Functions
# ========================================================================


def extract_bearer_token(authorization_header: str | None) -> str:
    """
    Extract JWT token from Authorization header.

    Args:
        authorization_header: Authorization header value (e.g., "Bearer eyJ...")

    Returns:
        JWT token string

    Raises:
        AuthenticationError: If header is missing or malformed

    Example:
        token = extract_bearer_token(request.headers.get("Authorization"))
    """
    if not authorization_header:
        raise AuthenticationError("Missing Authorization header")

    parts = authorization_header.split()

    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthenticationError("Invalid Authorization header format (expected 'Bearer <token>')")

    return parts[1]


def get_company_id_from_token(token: str) -> str:
    """
    Extract company_id from JWT token.

    Convenience function for common use case of extracting company_id.

    Args:
        token: JWT token string

    Returns:
        company_id claim value

    Raises:
        AuthenticationError: If token is invalid or missing company_id claim

    Example:
        company_id = get_company_id_from_token(token)
    """
    jwt_manager = JWTManager()
    claims = jwt_manager.verify_token(token)
    return claims["company_id"]


def create_email_approval_token(request_id: str, company_id: str, expires_hours: int = 72) -> str:
    """
    Create JWT token for email approval link.

    Email approval links include JWT token with limited expiration for security.
    Token includes request_id and company_id for validation.

    Args:
        request_id: Decision request ID
        company_id: Company ID (for multi-tenancy)
        expires_hours: Token expiration in hours (default: 72 hours)

    Returns:
        JWT token for email link

    Example:
        token = create_email_approval_token("req-12345", "acme-corp")
        approval_url = f"https://api.lassare.com/v1/decisions/req-12345/decide?token={token}"
    """
    jwt_manager = JWTManager()
    return jwt_manager.create_token(
        subject=request_id,
        company_id=company_id,
        additional_claims={"type": "email_approval"},
        expires_delta=timedelta(hours=expires_hours),
    )


def validate_token_and_company(token: str, expected_company_id: str) -> dict[str, Any]:
    """
    Validate JWT token and verify company_id matches expected value.

    Convenience function combining token verification and company validation.

    Args:
        token: JWT token string
        expected_company_id: Expected company_id value

    Returns:
        Decoded token claims

    Raises:
        AuthenticationError: If token is invalid
        ForbiddenError: If company_id doesn't match

    Example:
        # In API endpoint
        claims = validate_token_and_company(token, decision_request.company_id)
    """
    jwt_manager = JWTManager()
    claims = jwt_manager.verify_token(token)
    jwt_manager.validate_company_access(claims["company_id"], expected_company_id)
    return claims


# ========================================================================
# Global instance for convenience
# ========================================================================

# Singleton instance for application-wide use
jwt_manager = JWTManager()


# ========================================================================
# Simple Helper Functions for Middleware
# ========================================================================


def decode_jwt(token: str) -> dict[str, Any]:
    """
    Decode and verify JWT token (helper for middleware).

    Args:
        token: JWT token string

    Returns:
        Decoded token claims

    Raises:
        AuthenticationError: If token is invalid
    """
    return jwt_manager.verify_token(token)


def validate_company_id(company_id: str) -> bool:
    """
    Validate company_id format (helper for middleware).

    Args:
        company_id: Company ID to validate

    Returns:
        True if valid format, False otherwise

    Example:
        if not validate_company_id("comp_123"):
            raise ForbiddenError("Invalid company_id")
    """
    # Company ID must start with "comp_" and be alphanumeric + underscores
    if not company_id or not isinstance(company_id, str):
        return False

    if not company_id.startswith("comp_"):
        return False

    # Must have at least some characters after the prefix
    if len(company_id) <= 5:
        return False

    # Check that the rest is alphanumeric + underscores + hyphens (URL-safe base64)
    suffix = company_id[5:]
    return suffix.replace("_", "").replace("-", "").isalnum()
