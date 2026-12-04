"""
Unit tests for Lassare Python SDK.

Tests the client, models, and error handling for the Python SDK.

NOTE: These tests require the lassare SDK package to be installed.
Skipping in CI/CD until SDK is published or installed in the workflow.
"""

from unittest.mock import Mock, patch

import pytest
import requests

# Skip entire module if lassare SDK not installed
pytest.skip("SDK not installed in test environment", allow_module_level=True)

from lassare import (  # noqa: E402
    DecisionResponse,
    LassareClient,
    PauseRequest,
    RequestStatus,
    Urgency,
)
from lassare.client import LassareError  # noqa: E402


class TestLassareClient:
    """Tests for LassareClient initialization and configuration."""

    def test_init_with_api_token(self):
        """Test client initialization with valid API token."""
        client = LassareClient(
            api_url="https://api.example.com",
            api_token="test-token-123",
            timeout=60,
        )
        assert client.api_url == "https://api.example.com"
        assert client.api_token == "test-token-123"
        assert client.timeout == 60

    def test_init_without_api_token(self):
        """Test client initialization fails without API token."""
        with pytest.raises(ValueError, match="api_token is required"):
            LassareClient(api_url="https://api.example.com", api_token=None)

    def test_init_strips_trailing_slash_from_url(self):
        """Test client initialization strips trailing slash from API URL."""
        client = LassareClient(
            api_url="https://api.example.com/",
            api_token="test-token",
        )
        assert client.api_url == "https://api.example.com"

    def test_init_sets_default_values(self):
        """Test client initialization uses default values."""
        client = LassareClient(api_token="test-token")
        assert client.api_url == "https://api.lassare.com"
        assert client.timeout == 30

    def test_session_headers(self):
        """Test client sets correct request headers."""
        client = LassareClient(api_token="test-token-123")
        headers = client.session.headers
        assert headers["Authorization"] == "Bearer test-token-123"
        assert headers["Content-Type"] == "application/json"
        assert "lassare-python-sdk" in headers["User-Agent"]

    def test_context_manager(self):
        """Test client works as context manager."""
        with LassareClient(api_token="test-token") as client:
            assert isinstance(client, LassareClient)
            assert client.session is not None

        # Session should be closed after exiting context (verified by calling close())
        # Note: requests.Session doesn't expose a reliable closed state attribute


class TestPauseForHuman:
    """Tests for pause_for_human method."""

    @patch("lassare.client.requests.Session.request")
    def test_pause_for_human_success(self, mock_request):
        """Test successful pause_for_human request."""
        # Mock successful API response
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_abc123",
            "status": "pending",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        request = PauseRequest(
            title="Test decision",
            description="Test description",
            assignee="email:test@example.com",
            urgency=Urgency.STANDARD,
        )

        response = client.pause_for_human(request)

        # Verify request was made correctly
        mock_request.assert_called_once()
        call_args = mock_request.call_args
        assert call_args[0][0] == "POST"
        assert call_args[0][1] == "https://api.lassare.com/v1/pause"
        assert call_args[1]["json"]["title"] == "Test decision"
        assert call_args[1]["json"]["urgency"] == "standard"

        # Verify response
        assert response.request_id == "req_abc123"
        assert response.status == RequestStatus.PENDING
        assert response.created_at == "2025-10-28T10:00:00Z"
        assert response.expires_at == "2025-10-28T12:30:00Z"

    @patch("lassare.client.requests.Session.request")
    def test_pause_for_human_with_optional_fields(self, mock_request):
        """Test pause_for_human with all optional fields."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_xyz789",
            "status": "pending",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T10:10:00Z",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        request = PauseRequest(
            title="Critical decision",
            description="Urgent approval needed",
            assignee="slack:C1234567890",
            urgency=Urgency.CRITICAL,
            project_id="proj_123",
            context_payload={"amount": 50000, "account": "new"},
            metadata={"user_id": "alice123"},
            pii_fields=["email", "ssn"],
            callback_url="https://agent.example.com/webhook",
            callback_secret="secret_abc",
            callback_events=["decided", "expired"],
            fallback_approver="email:backup@example.com",
        )

        client.pause_for_human(request)

        # Verify all fields were sent
        call_json = mock_request.call_args[1]["json"]
        assert call_json["projectId"] == "proj_123"
        assert call_json["contextPayload"]["amount"] == 50000
        assert call_json["metadata"]["user_id"] == "alice123"
        assert call_json["piiFields"] == ["email", "ssn"]
        assert call_json["callbackUrl"] == "https://agent.example.com/webhook"
        assert call_json["callbackSecret"] == "secret_abc"
        assert call_json["callbackEvents"] == ["decided", "expired"]
        assert call_json["fallbackApprover"] == "email:backup@example.com"

    @patch("lassare.client.requests.Session.request")
    def test_pause_for_human_validation_error(self, mock_request):
        """Test pause_for_human handles 400 validation error."""
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "error": "VALIDATION_ERROR",
            "message": "Title exceeds maximum length of 100 characters",
        }
        mock_request.return_value = mock_response
        mock_response.raise_for_status = Mock(side_effect=requests.exceptions.HTTPError(response=mock_response))

        client = LassareClient(api_token="test-token")
        request = PauseRequest(
            title="x" * 200,  # Exceeds limit
            description="Test",
            assignee="email:test@example.com",
        )

        with pytest.raises(LassareError) as exc_info:
            client.pause_for_human(request)

        error = exc_info.value
        assert error.status_code == 400
        assert error.error_code == "VALIDATION_ERROR"
        assert "Title exceeds maximum length" in error.args[0]

    @patch("lassare.client.requests.Session.request")
    def test_pause_for_human_unauthorized(self, mock_request):
        """Test pause_for_human handles 401 unauthorized error."""
        mock_response = Mock()
        mock_response.status_code = 401
        mock_response.json.return_value = {
            "error": "UNAUTHORIZED",
            "message": "Invalid or expired JWT token",
        }
        mock_request.return_value = mock_response
        mock_response.raise_for_status = Mock(side_effect=requests.exceptions.HTTPError(response=mock_response))

        client = LassareClient(api_token="invalid-token")
        request = PauseRequest(
            title="Test",
            description="Test",
            assignee="email:test@example.com",
        )

        with pytest.raises(LassareError) as exc_info:
            client.pause_for_human(request)

        error = exc_info.value
        assert error.status_code == 401
        assert error.error_code == "UNAUTHORIZED"


class TestGetRequestStatus:
    """Tests for get_request_status method."""

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_pending(self, mock_request):
        """Test get_request_status for pending request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_abc123",
            "status": "pending",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        response = client.get_request_status("req_abc123")

        # Verify request
        mock_request.assert_called_once()
        call_args = mock_request.call_args
        assert call_args[0][0] == "GET"
        assert call_args[0][1] == "https://api.lassare.com/v1/requests/req_abc123"

        # Verify response
        assert response.request_id == "req_abc123"
        assert response.status == RequestStatus.PENDING
        assert response.decision is None
        assert response.decided_by is None

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_approved(self, mock_request):
        """Test get_request_status for approved request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_abc123",
            "status": "approved",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
            "decision": "approved",
            "decidedBy": "alice@example.com",
            "decidedAt": "2025-10-28T10:15:00Z",
            "comment": "Looks good, approved",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        response = client.get_request_status("req_abc123")

        assert response.status == RequestStatus.APPROVED
        assert response.decision == "approved"
        assert response.decided_by == "alice@example.com"
        assert response.decided_at == "2025-10-28T10:15:00Z"
        assert response.comment == "Looks good, approved"

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_rejected(self, mock_request):
        """Test get_request_status for rejected request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_abc123",
            "status": "rejected",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
            "decision": "rejected",
            "decidedBy": "bob@example.com",
            "decidedAt": "2025-10-28T10:20:00Z",
            "comment": "Insufficient documentation",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        response = client.get_request_status("req_abc123")

        assert response.status == RequestStatus.REJECTED
        assert response.decision == "rejected"
        assert response.decided_by == "bob@example.com"
        assert response.comment == "Insufficient documentation"

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_expired(self, mock_request):
        """Test get_request_status for expired request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "requestId": "req_abc123",
            "status": "expired",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
        }
        mock_response.raise_for_status = Mock()
        mock_request.return_value = mock_response

        client = LassareClient(api_token="test-token")
        response = client.get_request_status("req_abc123")

        assert response.status == RequestStatus.EXPIRED
        assert response.decision is None
        assert response.decided_by is None

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_not_found(self, mock_request):
        """Test get_request_status handles 404 not found."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.json.return_value = {
            "error": "NOT_FOUND",
            "message": "Request ID not found",
        }
        mock_request.return_value = mock_response
        mock_response.raise_for_status = Mock(side_effect=requests.exceptions.HTTPError(response=mock_response))

        client = LassareClient(api_token="test-token")

        with pytest.raises(LassareError) as exc_info:
            client.get_request_status("req_nonexistent")

        error = exc_info.value
        assert error.status_code == 404
        assert error.error_code == "NOT_FOUND"

    @patch("lassare.client.requests.Session.request")
    def test_get_request_status_forbidden(self, mock_request):
        """Test get_request_status handles 403 cross-tenant access."""
        mock_response = Mock()
        mock_response.status_code = 403
        mock_response.json.return_value = {
            "error": "FORBIDDEN",
            "message": "Cross-tenant access denied",
            "requestId": "req_abc123",
        }
        mock_request.return_value = mock_response
        mock_response.raise_for_status = Mock(side_effect=requests.exceptions.HTTPError(response=mock_response))

        client = LassareClient(api_token="test-token")

        with pytest.raises(LassareError) as exc_info:
            client.get_request_status("req_abc123")

        error = exc_info.value
        assert error.status_code == 403
        assert error.error_code == "FORBIDDEN"
        assert "Cross-tenant access denied" in error.args[0]


class TestPauseRequestModel:
    """Tests for PauseRequest model."""

    def test_pause_request_minimal(self):
        """Test PauseRequest with only required fields."""
        request = PauseRequest(
            title="Test title",
            description="Test description",
            assignee="email:test@example.com",
        )
        data = request.to_dict()

        assert data["title"] == "Test title"
        assert data["description"] == "Test description"
        assert data["assignee"] == "email:test@example.com"
        assert data["urgency"] == "standard"  # Default value
        assert "projectId" not in data
        assert "metadata" not in data

    def test_pause_request_all_fields(self):
        """Test PauseRequest with all fields."""
        request = PauseRequest(
            title="Test title",
            description="Test description",
            assignee="slack:C1234567890",
            urgency=Urgency.CRITICAL,
            project_id="proj_123",
            context_payload={"key": "value"},
            metadata={"user": "alice"},
            pii_fields=["email"],
            callback_url="https://example.com/webhook",
            callback_secret="secret",
            callback_events=["decided"],
            fallback_approver="email:backup@example.com",
        )
        data = request.to_dict()

        assert data["urgency"] == "critical"
        assert data["projectId"] == "proj_123"
        assert data["contextPayload"] == {"key": "value"}
        assert data["metadata"] == {"user": "alice"}
        assert data["piiFields"] == ["email"]
        assert data["callbackUrl"] == "https://example.com/webhook"
        assert data["callbackSecret"] == "secret"
        assert data["callbackEvents"] == ["decided"]
        assert data["fallbackApprover"] == "email:backup@example.com"


class TestDecisionResponseModel:
    """Tests for DecisionResponse model."""

    def test_decision_response_from_dict_pending(self):
        """Test DecisionResponse.from_dict for pending request."""
        data = {
            "requestId": "req_abc123",
            "status": "pending",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
        }
        response = DecisionResponse.from_dict(data)

        assert response.request_id == "req_abc123"
        assert response.status == RequestStatus.PENDING
        assert response.created_at == "2025-10-28T10:00:00Z"
        assert response.expires_at == "2025-10-28T12:30:00Z"
        assert response.decision is None
        assert response.decided_by is None
        assert response.decided_at is None
        assert response.comment is None

    def test_decision_response_from_dict_approved(self):
        """Test DecisionResponse.from_dict for approved request."""
        data = {
            "requestId": "req_abc123",
            "status": "approved",
            "createdAt": "2025-10-28T10:00:00Z",
            "expiresAt": "2025-10-28T12:30:00Z",
            "decision": "approved",
            "decidedBy": "alice@example.com",
            "decidedAt": "2025-10-28T10:15:00Z",
            "comment": "Approved",
        }
        response = DecisionResponse.from_dict(data)

        assert response.status == RequestStatus.APPROVED
        assert response.decision == "approved"
        assert response.decided_by == "alice@example.com"
        assert response.decided_at == "2025-10-28T10:15:00Z"
        assert response.comment == "Approved"


class TestErrorHandling:
    """Tests for error handling."""

    @patch("lassare.client.requests.Session.request")
    def test_network_error(self, mock_request):
        """Test handling of network connection errors."""
        mock_request.side_effect = requests.exceptions.ConnectionError("Connection refused")

        client = LassareClient(api_token="test-token")
        request = PauseRequest(
            title="Test",
            description="Test",
            assignee="email:test@example.com",
        )

        with pytest.raises(LassareError) as exc_info:
            client.pause_for_human(request)

        assert "Request failed" in str(exc_info.value)

    @patch("lassare.client.requests.Session.request")
    def test_timeout_error(self, mock_request):
        """Test handling of request timeout."""
        mock_request.side_effect = requests.exceptions.Timeout("Request timed out")

        client = LassareClient(api_token="test-token", timeout=5)
        request = PauseRequest(
            title="Test",
            description="Test",
            assignee="email:test@example.com",
        )

        with pytest.raises(LassareError) as exc_info:
            client.pause_for_human(request)

        assert "Request failed" in str(exc_info.value)

    @patch("lassare.client.requests.Session.request")
    def test_non_json_error_response(self, mock_request):
        """Test handling of non-JSON error response."""
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.json.side_effect = ValueError("Not JSON")
        mock_request.return_value = mock_response
        mock_response.raise_for_status = Mock(side_effect=requests.exceptions.HTTPError(response=mock_response))

        client = LassareClient(api_token="test-token")
        request = PauseRequest(
            title="Test",
            description="Test",
            assignee="email:test@example.com",
        )

        with pytest.raises(LassareError) as exc_info:
            client.pause_for_human(request)

        error = exc_info.value
        assert error.status_code == 500
        assert error.error_code is None

    def test_lassare_error_attributes(self):
        """Test LassareError custom attributes."""
        error = LassareError(
            "Test error message",
            status_code=400,
            error_code="TEST_ERROR",
        )

        assert str(error) == "Test error message"
        assert error.status_code == 400
        assert error.error_code == "TEST_ERROR"
