"""
Unit tests for DecisionRequest model

Tests:
- DecisionRequest model validation and serialization
- Pydantic validation rules
- Field aliases (camelCase <-> snake_case)
- Optional fields and defaults
"""

import pytest
from pydantic import ValidationError

from src.models.decision_request import DecisionRequest


class TestDecisionRequestModel:
    """Test DecisionRequest model validation and behavior."""

    def test_create_decision_request_minimal(self):
        """Test creating DecisionRequest with minimal required fields."""
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={"data": "test"},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )

        assert request.request_id == "req_123"
        assert request.project_id == "proj_456"
        assert request.company_id == "comp_789"
        assert request.status == "pending"
        assert request.urgency == "standard"  # Default
        assert request.callback_events == ["decided", "expired"]  # Default

    def test_create_decision_request_full(self):
        """Test creating DecisionRequest with all fields."""
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={"title": "Test", "data": "value"},
            status="approved",
            urgency="critical",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T10:10:00Z",
            reminderAt="2025-10-28T10:02:00Z",
            escalateAt="2025-10-28T10:05:00Z",
            decidedBy="user@example.com",
            decidedAt="2025-10-28T10:05:30Z",
            piiFields=["ssn", "email"],
            fallbackApprover="email:manager@example.com",
            callbackUrl="https://api.example.com/callback",
            callbackSecret="secret123",
            callbackEvents=["decided"],
        )

        assert request.urgency == "critical"
        assert request.decided_by == "user@example.com"
        assert request.pii_fields == ["ssn", "email"]
        assert request.fallback_approver == "email:manager@example.com"
        assert request.callback_url == "https://api.example.com/callback"
        assert request.callback_events == ["decided"]

    def test_field_aliases_work(self):
        """Test that camelCase aliases work correctly."""
        # Create with camelCase (API format)
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={"data": "test"},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )

        # Access with snake_case (Python format)
        assert request.request_id == "req_123"
        assert request.project_id == "proj_456"
        assert request.company_id == "comp_789"
        assert request.context_payload == {"data": "test"}
        assert request.created_at == "2025-10-28T10:00:00Z"

    def test_status_literal_validation(self):
        """Test that status field only accepts valid values."""
        # Valid status
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )
        assert request.status == "pending"

        # Invalid status should raise ValidationError
        with pytest.raises(ValidationError):
            DecisionRequest(
                requestId="req_123",
                projectId="proj_456",
                companyId="comp_789",
                contextPayload={},
                status="invalid_status",  # Not in Literal
                createdAt="2025-10-28T10:00:00Z",
                expiresAt="2025-10-28T12:00:00Z",
                reminderAt="2025-10-28T10:30:00Z",
                escalateAt="2025-10-28T11:00:00Z",
            )

    def test_urgency_literal_validation(self):
        """Test that urgency field only accepts valid values."""
        # Valid urgency values
        for urgency in ["critical", "standard", "extended"]:
            request = DecisionRequest(
                requestId="req_123",
                projectId="proj_456",
                companyId="comp_789",
                contextPayload={},
                status="pending",
                urgency=urgency,
                createdAt="2025-10-28T10:00:00Z",
                expiresAt="2025-10-28T12:00:00Z",
                reminderAt="2025-10-28T10:30:00Z",
                escalateAt="2025-10-28T11:00:00Z",
            )
            assert request.urgency == urgency

        # Invalid urgency
        with pytest.raises(ValidationError):
            DecisionRequest(
                requestId="req_123",
                projectId="proj_456",
                companyId="comp_789",
                contextPayload={},
                status="pending",
                urgency="invalid",
                createdAt="2025-10-28T10:00:00Z",
                expiresAt="2025-10-28T12:00:00Z",
                reminderAt="2025-10-28T10:30:00Z",
                escalateAt="2025-10-28T11:00:00Z",
            )

    def test_callback_events_default(self):
        """Test that callback_events defaults to both decided and expired."""
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )

        assert request.callback_events == ["decided", "expired"]

    def test_optional_fields_are_none(self):
        """Test that optional fields default to None."""
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )

        assert request.decided_by is None
        assert request.decided_at is None
        assert request.pii_fields is None
        assert request.fallback_approver is None
        assert request.callback_url is None
        assert request.callback_secret is None

    def test_model_dict_serialization(self):
        """Test converting model to dict with aliases."""
        request = DecisionRequest(
            requestId="req_123",
            projectId="proj_456",
            companyId="comp_789",
            contextPayload={"data": "test"},
            status="pending",
            createdAt="2025-10-28T10:00:00Z",
            expiresAt="2025-10-28T12:00:00Z",
            reminderAt="2025-10-28T10:30:00Z",
            escalateAt="2025-10-28T11:00:00Z",
        )

        # Serialize with aliases (for API responses)
        data = request.model_dump(by_alias=True)

        assert data["requestId"] == "req_123"
        assert data["projectId"] == "proj_456"
        assert data["companyId"] == "comp_789"
        assert data["contextPayload"] == {"data": "test"}
        assert data["createdAt"] == "2025-10-28T10:00:00Z"
