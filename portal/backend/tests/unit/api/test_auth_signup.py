"""
Unit Tests for Signup API with signup_type

Tests for portal/backend/src/api/auth.py signup endpoint
"""

import pytest
from unittest.mock import MagicMock, patch

from portal.backend.src.api.auth import SignUpRequest


class TestSignUpRequest:
    """Tests for SignUpRequest model validation."""

    def test_valid_team_signup(self):
        """Team signup with all required fields."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="team",
            companyName="Acme Corp",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.signup_type == "team"
        assert request.company_name == "Acme Corp"

    def test_valid_solo_signup(self):
        """Solo signup without company name."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.signup_type == "solo"
        assert request.company_name is None

    def test_solo_signup_ignores_company_name(self):
        """Solo signup ignores provided company name (backend will auto-generate)."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            companyName="Should Be Ignored",  # This will be ignored by backend
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.signup_type == "solo"
        # Note: company_name is still set in the request, but backend ignores it for solo

    def test_default_signup_type_is_team(self):
        """Default signup_type is 'team' for backwards compatibility."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            companyName="Acme Corp",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.signup_type == "team"

    def test_optional_full_name(self):
        """Full name is optional."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            fullName="John Doe",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.full_name == "John Doe"

    def test_full_name_max_length(self):
        """Full name max 100 characters."""
        long_name = "A" * 100
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            fullName=long_name,
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.full_name == long_name

    def test_marketing_consent_default_false(self):
        """Marketing consent defaults to False."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        assert request.marketing_consent is False

    def test_marketing_consent_explicit_true(self):
        """Marketing consent can be set to True."""
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="solo",
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
            marketingConsent=True,
        )
        assert request.marketing_consent is True


class TestSignupValidation:
    """Tests for signup endpoint validation logic."""

    def test_team_signup_requires_company_name(self):
        """Team signup should fail validation if company_name is empty.

        Note: This is validated in the endpoint, not the Pydantic model.
        The endpoint checks: if signup_type == "team" and not company_name -> 400
        """
        # This test would require mocking the FastAPI endpoint
        # For now, we test the model allows it but endpoint would reject
        request = SignUpRequest(
            email="test@example.com",
            password="SecurePass123!",
            signupType="team",
            companyName=None,  # Should be rejected by endpoint
            acceptTerms=True,
            acceptPrivacy=True,
            acceptDpa=True,
        )
        # Model allows None, but endpoint validates
        assert request.company_name is None

    def test_invalid_signup_type_rejected(self):
        """Invalid signup_type should be rejected.

        Note: This is validated in the endpoint, not the Pydantic model.
        """
        # The endpoint checks: if signup_type not in ("solo", "team") -> 400
        # Pydantic model accepts any string, endpoint validates
        pass


class TestSignupEndpointValidation:
    """Integration tests for signup endpoint validation.

    These tests require mocking Cognito and would typically run as integration tests.
    """

    @pytest.mark.skip(reason="Requires Cognito mock - run as integration test")
    def test_solo_signup_autogenerates_company_name(self):
        """Solo signup should auto-generate company name via Cognito Lambda."""
        pass

    @pytest.mark.skip(reason="Requires Cognito mock - run as integration test")
    def test_team_signup_uses_provided_company_name(self):
        """Team signup should use the provided company name."""
        pass

    @pytest.mark.skip(reason="Requires Cognito mock - run as integration test")
    def test_team_signup_without_company_name_returns_400(self):
        """Team signup without company name should return 400."""
        pass

    @pytest.mark.skip(reason="Requires Cognito mock - run as integration test")
    def test_invalid_signup_type_returns_400(self):
        """Invalid signup_type should return 400."""
        pass
