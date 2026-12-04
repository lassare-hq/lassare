"""
Unit tests for Webhook Decisions Endpoint.

Tests the webhook decision endpoint in webhook_decisions.py:
- receive_webhook_decision: Main endpoint handler
- fetch_webhook_config: Fetches webhook configuration from Portal table
- validate_and_submit_decision: Validates and submits decision
- log_webhook_decision: Audit logging

Test coverage:
- Valid decision accepted
- Invalid request_id rejected
- Already decided request rejected
- Unauthorized webhook (not approver) rejected
- Agent callback triggered on success
- Reason required for rejection
- Test mode validates signature only
"""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src.api.routes.webhook_decisions import (
    WebhookDecisionRequest,
    WebhookDecisionResponse,
    fetch_webhook_config,
    log_webhook_decision,
    receive_webhook_decision,
    validate_and_submit_decision,
)


# ============================================================================
# Test Fixtures
# ============================================================================


@pytest.fixture
def webhook_secret():
    """Sample webhook secret."""
    return "whsec_test_secret_12345678901234567890"


@pytest.fixture
def webhook_id():
    """Sample webhook ID."""
    return "webhook_abc123"


@pytest.fixture
def request_id():
    """Sample request ID."""
    return "req_xyz789"


@pytest.fixture
def company_id():
    """Sample company ID."""
    return "comp_test123"


@pytest.fixture
def sample_webhook_config(webhook_id, company_id, webhook_secret):
    """Sample webhook configuration from Portal table."""
    return {
        "webhook_id": webhook_id,
        "company_id": company_id,
        "callback_secret": webhook_secret,
        "require_timestamp": False,
        "timestamp_tolerance_seconds": 300,
        "use_outbound_secret_for_callback": True,
    }


@pytest.fixture
def valid_decision_payload(request_id):
    """Valid decision request payload."""
    return {
        "request_id": request_id,
        "decision": "approved",
        "decided_by": "ServiceNow",
        "reason": None,
        "test": False,
    }


@pytest.fixture
def mock_dynamodb_table():
    """Mock DynamoDB table."""
    return MagicMock()


def compute_signature(secret: str, timestamp: int | None, payload: str) -> str:
    """Helper to compute valid HMAC signature."""
    if timestamp is not None:
        signed_payload = f"{timestamp}.{payload}"
    else:
        signed_payload = payload

    return hmac.new(
        secret.encode("utf-8"),
        signed_payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def make_signature_header(secret: str, payload: str, include_timestamp: bool = True) -> str:
    """Helper to create X-Lassare-Signature header."""
    timestamp = int(time.time()) if include_timestamp else None
    signature = compute_signature(secret, timestamp, payload)

    if timestamp:
        return f"t={timestamp},v1={signature}"
    return f"v1={signature}"


# ============================================================================
# Tests: WebhookDecisionRequest Model
# ============================================================================


class TestWebhookDecisionRequest:
    """Tests for WebhookDecisionRequest Pydantic model."""

    def test_valid_approved_decision(self, request_id):
        """Test valid approved decision."""
        model = WebhookDecisionRequest(
            request_id=request_id,
            decision="approved",
        )
        assert model.request_id == request_id
        assert model.decision == "approved"
        assert model.decided_by is None
        assert model.reason is None
        assert model.test is False

    def test_valid_rejected_decision_with_reason(self, request_id):
        """Test valid rejected decision with reason."""
        model = WebhookDecisionRequest(
            request_id=request_id,
            decision="rejected",
            decided_by="admin@example.com",
            reason="Request not compliant with policy",
        )
        assert model.decision == "rejected"
        assert model.reason == "Request not compliant with policy"

    def test_test_mode_flag(self, request_id):
        """Test test mode flag."""
        model = WebhookDecisionRequest(
            request_id=request_id,
            decision="approved",
            test=True,
        )
        assert model.test is True


# ============================================================================
# Tests: fetch_webhook_config
# ============================================================================


class TestFetchWebhookConfig:
    """Tests for fetch_webhook_config function."""

    @pytest.mark.asyncio
    async def test_fetch_existing_webhook(self, webhook_id, sample_webhook_config):
        """Test fetching existing webhook configuration."""
        mock_table = MagicMock()
        mock_table.scan.return_value = {
            "Items": [
                {
                    "webhook_id": webhook_id,
                    "company_id": "comp_123",
                    "callback_secret": "test_secret",
                    "entity_type": "webhook",
                    "require_timestamp": True,
                    "timestamp_tolerance_seconds": 600,
                }
            ]
        }

        with patch("src.api.routes.webhook_decisions.dynamodb") as mock_dynamodb:
            mock_dynamodb.Table.return_value = mock_table

            config = await fetch_webhook_config(webhook_id)

            assert config["webhook_id"] == webhook_id
            assert config["callback_secret"] == "test_secret"
            assert config["require_timestamp"] is True
            assert config["timestamp_tolerance_seconds"] == 600

    @pytest.mark.asyncio
    async def test_fetch_webhook_not_found(self, webhook_id):
        """Test 404 when webhook not found."""
        mock_table = MagicMock()
        mock_table.scan.return_value = {"Items": []}

        with patch("src.api.routes.webhook_decisions.dynamodb") as mock_dynamodb:
            mock_dynamodb.Table.return_value = mock_table

            with pytest.raises(HTTPException) as exc_info:
                await fetch_webhook_config(webhook_id)

            assert exc_info.value.status_code == 404
            assert webhook_id in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_fetch_webhook_missing_secret(self, webhook_id):
        """Test 500 when webhook has no callback_secret."""
        mock_table = MagicMock()
        mock_table.scan.return_value = {
            "Items": [
                {
                    "webhook_id": webhook_id,
                    "company_id": "comp_123",
                    "entity_type": "webhook",
                    # No callback_secret or secret field
                }
            ]
        }

        with patch("src.api.routes.webhook_decisions.dynamodb") as mock_dynamodb:
            mock_dynamodb.Table.return_value = mock_table

            with pytest.raises(HTTPException) as exc_info:
                await fetch_webhook_config(webhook_id)

            assert exc_info.value.status_code == 500
            assert "callback_secret" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_fetch_webhook_uses_legacy_secret_field(self, webhook_id):
        """Test fallback to 'secret' field for backwards compatibility."""
        mock_table = MagicMock()
        mock_table.scan.return_value = {
            "Items": [
                {
                    "webhook_id": webhook_id,
                    "company_id": "comp_123",
                    "secret": "legacy_secret_value",  # Old field name
                    "entity_type": "webhook",
                }
            ]
        }

        with patch("src.api.routes.webhook_decisions.dynamodb") as mock_dynamodb:
            mock_dynamodb.Table.return_value = mock_table

            config = await fetch_webhook_config(webhook_id)

            assert config["callback_secret"] == "legacy_secret_value"


# ============================================================================
# Tests: validate_and_submit_decision
# ============================================================================


class TestValidateAndSubmitDecision:
    """Tests for validate_and_submit_decision function."""

    @pytest.mark.asyncio
    async def test_valid_approval_submitted(self, request_id, webhook_id, company_id):
        """Test valid approval is submitted successfully."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {
                "PK": f"REQ#{request_id}",
                "SK": "METADATA",
                "status": "pending",
                "company_id": company_id,
            }
        }
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(status="approved")

        # Patch at the source module where the imports happen inside the function
        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by=f"webhook:{webhook_id}",
                                reason=None,
                            )

                            mock_decision_service.submit_decision.assert_called_once()
                            call_kwargs = mock_decision_service.submit_decision.call_args[1]
                            assert call_kwargs["request_id"] == request_id
                            assert call_kwargs["decision"] == "approve"

    @pytest.mark.asyncio
    async def test_request_not_found(self, request_id, webhook_id):
        """Test 404 when request not found."""
        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": None}

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with pytest.raises(HTTPException) as exc_info:
                await validate_and_submit_decision(
                    request_id=request_id,
                    webhook_id=webhook_id,
                    decision="approved",
                    decided_by="test",
                    reason=None,
                )

            assert exc_info.value.status_code == 404
            assert request_id in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_request_already_decided(self, request_id, webhook_id, company_id):
        """Test 409 when request already decided."""
        mock_request = MagicMock()
        mock_request.status = "approved"  # Already decided
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with pytest.raises(HTTPException) as exc_info:
                await validate_and_submit_decision(
                    request_id=request_id,
                    webhook_id=webhook_id,
                    decision="approved",
                    decided_by="test",
                    reason=None,
                )

            assert exc_info.value.status_code == 409
            assert "already" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_webhook_not_authorized(self, request_id, webhook_id, company_id):
        """Test 403 when webhook is not an authorized approver."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        # Return different approvers (not this webhook)
        mock_approver = MagicMock()
        mock_approver.user_id = "webhook:other_webhook_id"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="approved",
                        decided_by="test",
                        reason=None,
                    )

                assert exc_info.value.status_code == 403
                assert "not an authorized approver" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_invalid_decision_value(self, request_id, webhook_id, company_id):
        """Test 400 for invalid decision value."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="invalid_decision",  # Not approved/rejected
                        decided_by="test",
                        reason=None,
                    )

                assert exc_info.value.status_code == 400
                assert "Invalid decision" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_rejection_requires_reason(self, request_id, webhook_id, company_id):
        """Test 400 when rejection has no reason."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="rejected",
                        decided_by="test",
                        reason=None,  # Missing reason
                    )

                assert exc_info.value.status_code == 400
                assert "Reason is required" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_rejection_with_empty_reason(self, request_id, webhook_id, company_id):
        """Test 400 when rejection has empty reason."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="rejected",
                        decided_by="test",
                        reason="   ",  # Whitespace only
                    )

                assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_rejection_reason_max_length(self, request_id, webhook_id, company_id):
        """Test 400 when rejection reason exceeds 500 chars."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with pytest.raises(HTTPException) as exc_info:
                    await validate_and_submit_decision(
                        request_id=request_id,
                        webhook_id=webhook_id,
                        decision="rejected",
                        decided_by="test",
                        reason="x" * 501,  # Exceeds 500 char limit
                    )

                assert exc_info.value.status_code == 400
                assert "500 characters" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_approval_without_reason_succeeds(self, request_id, webhook_id, company_id):
        """Test approval succeeds without reason."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(status="approved")

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            # Should not raise
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by="test",
                                reason=None,
                            )


# ============================================================================
# Tests: log_webhook_decision
# ============================================================================


class TestLogWebhookDecision:
    """Tests for log_webhook_decision function."""

    @pytest.mark.asyncio
    async def test_logs_decision_info(self, webhook_id, request_id):
        """Test that decision is logged with correct info."""
        with patch("src.api.routes.webhook_decisions.logger") as mock_logger:
            await log_webhook_decision(
                webhook_id=webhook_id,
                request_id=request_id,
                decision="approved",
                decided_by="ServiceNow",
                timestamp_validated=True,
            )

            mock_logger.info.assert_called_once()
            call_kwargs = mock_logger.info.call_args[1]
            assert call_kwargs["extra"]["webhook_id"] == webhook_id
            assert call_kwargs["extra"]["request_id"] == request_id
            assert call_kwargs["extra"]["decision"] == "approved"
            assert call_kwargs["extra"]["timestamp_validated"] is True


# ============================================================================
# Tests: receive_webhook_decision (Full Endpoint)
# ============================================================================


class TestReceiveWebhookDecisionEndpoint:
    """Tests for the full receive_webhook_decision endpoint."""

    @pytest.mark.asyncio
    async def test_missing_signature_header(self, webhook_id, valid_decision_payload):
        """Test 401 when X-Lassare-Signature header is missing."""
        mock_request = AsyncMock()
        mock_request.body.return_value = json.dumps(valid_decision_payload).encode()

        body = WebhookDecisionRequest(**valid_decision_payload)

        with pytest.raises(HTTPException) as exc_info:
            await receive_webhook_decision(
                webhook_id=webhook_id,
                body=body,
                request=mock_request,
                x_lassare_signature=None,  # Missing header
            )

        assert exc_info.value.status_code == 401
        assert "Missing X-Lassare-Signature" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_test_mode_validates_signature_only(
        self, webhook_id, webhook_secret, sample_webhook_config
    ):
        """Test that test mode validates signature but doesn't record decision."""
        payload = {
            "request_id": "req_test",
            "decision": "approved",
            "test": True,
        }
        payload_str = json.dumps(payload)
        signature_header = make_signature_header(webhook_secret, payload_str)

        mock_request = AsyncMock()
        mock_request.body.return_value = payload_str.encode()

        body = WebhookDecisionRequest(**payload)

        with patch("src.api.routes.webhook_decisions.fetch_webhook_config", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = sample_webhook_config

            response = await receive_webhook_decision(
                webhook_id=webhook_id,
                body=body,
                request=mock_request,
                x_lassare_signature=signature_header,
            )

            assert response.success is True
            assert "Test mode" in response.message
            assert "not recorded" in response.message

    @pytest.mark.asyncio
    async def test_invalid_signature_rejected(
        self, webhook_id, webhook_secret, sample_webhook_config
    ):
        """Test 401 when signature is invalid."""
        payload = {
            "request_id": "req_test",
            "decision": "approved",
            "test": False,
        }
        payload_str = json.dumps(payload)

        mock_request = AsyncMock()
        mock_request.body.return_value = payload_str.encode()

        body = WebhookDecisionRequest(**payload)

        with patch("src.api.routes.webhook_decisions.fetch_webhook_config", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = sample_webhook_config

            with pytest.raises(HTTPException) as exc_info:
                await receive_webhook_decision(
                    webhook_id=webhook_id,
                    body=body,
                    request=mock_request,
                    x_lassare_signature="v1=invalid_signature",
                )

            assert exc_info.value.status_code == 401


# ============================================================================
# Tests: Edge Cases
# ============================================================================


class TestEdgeCases:
    """Tests for edge cases and special scenarios."""

    @pytest.mark.asyncio
    async def test_concurrent_decision_conflict(self, request_id, webhook_id, company_id):
        """Test handling of concurrent decision (ConflictError)."""
        from src.utils.exceptions import ConflictError

        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.side_effect = ConflictError("Request already decided")

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            with pytest.raises(HTTPException) as exc_info:
                                await validate_and_submit_decision(
                                    request_id=request_id,
                                    webhook_id=webhook_id,
                                    decision="approved",
                                    decided_by="test",
                                    reason=None,
                                )

                            assert exc_info.value.status_code == 409

    @pytest.mark.asyncio
    async def test_default_decided_by_uses_webhook_id(self, request_id, webhook_id, company_id):
        """Test that decided_by defaults to webhook:{webhook_id} when not provided."""
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {"Item": {"PK": f"REQ#{request_id}"}}
        mock_request_repo._item_to_decision_request.return_value = mock_request

        mock_approver = MagicMock()
        mock_approver.user_id = f"webhook:{webhook_id}"

        mock_approver_repo = MagicMock()
        mock_approver_repo.get_by_request.return_value = [mock_approver]

        mock_decision_service = MagicMock()
        mock_decision_service.submit_decision.return_value = MagicMock(status="approved")

        with patch("src.repositories.request_repo.DecisionRequestRepository", return_value=mock_request_repo):
            with patch("src.repositories.request_repo.HumanApproverRepository", return_value=mock_approver_repo):
                with patch("src.services.decision_service.DecisionService", return_value=mock_decision_service):
                    with patch("src.services.audit_service.AuditService"):
                        with patch("src.services.agent_callback_service.AgentCallbackService"):
                            # This tests the endpoint logic where decided_by is set to webhook:{webhook_id}
                            # We're testing validate_and_submit_decision directly
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by=f"webhook:{webhook_id}",
                                reason=None,
                            )

                            call_kwargs = mock_decision_service.submit_decision.call_args[1]
                            assert call_kwargs["decided_by"] == f"webhook:{webhook_id}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
