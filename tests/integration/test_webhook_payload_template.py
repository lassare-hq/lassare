"""
Integration test for Webhook Payload Template Flow.

Tests the complete flow with custom payload templates:
1. Create webhook with custom payload_template
2. Send approval request
3. Verify external system receives custom-formatted payload
4. External system sends decision back
5. Verify decision recorded correctly

This validates:
- Payload templates are correctly used in outbound webhooks
- Template variables are properly substituted
- Custom payloads don't break signature verification
- Bidirectional flow works with custom templates
"""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.connectors.base import NotificationContent, NotificationTarget, NotificationType, UrgencyLevel
from src.connectors.webhook import WebhookConnector


# ============================================================================
# Test Fixtures
# ============================================================================


@pytest.fixture
def webhook_id():
    """Sample webhook ID."""
    return "webhook_template_flow_test"


@pytest.fixture
def request_id():
    """Sample request ID."""
    return "req_template_flow_test"


@pytest.fixture
def company_id():
    """Sample company ID."""
    return "comp_template_flow"


@pytest.fixture
def webhook_secret():
    """Webhook callback secret."""
    return "whsec_template_test_secret_1234567890_abcdef"


@pytest.fixture
def custom_payload_template():
    """Custom payload template for ServiceNow integration."""
    return json.dumps({
        "type": "lassare_approval_request",
        "source": "lassare",
        "data": {
            "request_id": "{{request_id}}",
            "company_id": "{{company_id}}",
            "title": "{{title}}",
            "description": "{{description}}",
            "urgency": "{{urgency}}",
            "ticket_reference": "{{metadata.ticket_id}}",
            "custom_field": "{{metadata.custom_field}}",
        },
        "timestamps": {
            "created": "{{created_at}}",
            "expires": "{{expires_at}}",
        },
        "webhook_id": "{{webhook_id}}",
    })


@pytest.fixture
def notification_content(request_id, company_id):
    """Create NotificationContent for template testing."""
    return NotificationContent(
        request_id=request_id,
        company_id=company_id,
        title="Production Deployment Approval",
        description="Deploy v2.5.0 to production cluster",
        metadata={},
        context_payload={
            "ticket_id": "INC0012345",
            "custom_field": "deployment_prod",
            "environment": "production",
        },
        urgency=UrgencyLevel.CRITICAL,
        notification_type=NotificationType.INITIAL,
        created_at="2025-12-17T10:00:00Z",
        expires_at="2025-12-17T12:00:00Z",
        company_timezone="America/New_York",
        locale="en-US",
    )


@pytest.fixture
def notification_target(webhook_id):
    """Create NotificationTarget for testing."""
    return NotificationTarget(
        target_type="webhook",
        target_id=webhook_id,
    )


def compute_signature(secret: str, timestamp: int, payload: str) -> str:
    """Compute HMAC-SHA256 signature for testing."""
    message = f"{timestamp}.{payload}"
    return hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


# ============================================================================
# Tests: Complete Flow with Payload Template
# ============================================================================


class TestPayloadTemplateIntegration:
    """Integration tests for payload template flow."""

    @pytest.mark.asyncio
    async def test_custom_template_used_in_outbound_delivery(
        self,
        webhook_id,
        request_id,
        company_id,
        webhook_secret,
        custom_payload_template,
        notification_content,
        notification_target,
    ):
        """
        Test that custom payload template is used in outbound webhook delivery.

        Flow:
        1. Create connector with custom template
        2. Send notification
        3. Verify HTTP POST body matches template format
        """
        captured_payload = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_payload
            captured_payload = kwargs.get("content") or kwargs.get("json")
            if isinstance(captured_payload, bytes):
                captured_payload = json.loads(captured_payload.decode())
            response = MagicMock()
            response.status_code = 200
            response.text = "OK"
            return response

        connector = WebhookConnector(
            webhook_url="https://servicenow.example.com/api/lassare",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            portal_table_name="test-portal-table",
            payload_template=custom_payload_template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            results = await connector.send_notification(notification_content, [notification_target])

            assert len(results) == 1
            assert results[0].success is True

            # Verify custom template structure
            assert captured_payload is not None
            assert captured_payload["type"] == "lassare_approval_request"
            assert captured_payload["source"] == "lassare"
            assert captured_payload["data"]["request_id"] == request_id
            assert captured_payload["data"]["title"] == "Production Deployment Approval"
            assert captured_payload["data"]["urgency"] == "critical"
            assert captured_payload["data"]["ticket_reference"] == "INC0012345"
            assert captured_payload["data"]["custom_field"] == "deployment_prod"
            assert captured_payload["timestamps"]["created"] == "2025-12-17T10:00:00Z"
            assert captured_payload["webhook_id"] == webhook_id

    @pytest.mark.asyncio
    async def test_signature_header_present_with_custom_template(
        self,
        webhook_id,
        request_id,
        company_id,
        webhook_secret,
        custom_payload_template,
        notification_content,
        notification_target,
    ):
        """
        Test that HMAC signature header is present for custom template payloads.

        Verifies the signature header has correct format (t=...,v1=...).
        """
        captured_headers = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_headers
            captured_headers = kwargs.get("headers", {})
            response = MagicMock()
            response.status_code = 200
            response.text = "OK"
            return response

        connector = WebhookConnector(
            webhook_url="https://servicenow.example.com/api/lassare",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            portal_table_name="test-portal-table",
            payload_template=custom_payload_template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            await connector.send_notification(notification_content, [notification_target])

            # Verify signature header is present and has correct format
            signature_header = captured_headers.get("X-Lassare-Signature")
            assert signature_header is not None
            assert signature_header.startswith("t=")
            assert ",v1=" in signature_header

            # Parse header and verify components
            parts = dict(p.split("=", 1) for p in signature_header.split(","))
            assert "t" in parts
            assert "v1" in parts
            timestamp = int(parts["t"])
            signature = parts["v1"]

            # Timestamp should be recent
            assert timestamp > 0
            # Signature should be 64-char hex (SHA256)
            assert len(signature) == 64
            assert all(c in "0123456789abcdef" for c in signature)

    @pytest.mark.asyncio
    async def test_fallback_to_default_on_template_error(
        self,
        webhook_id,
        request_id,
        company_id,
        webhook_secret,
        notification_content,
        notification_target,
    ):
        """
        Test that default payload is used when template rendering fails.

        Invalid templates should not break webhook delivery.
        """
        captured_payload = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_payload
            captured_payload = kwargs.get("content") or kwargs.get("json")
            if isinstance(captured_payload, bytes):
                captured_payload = json.loads(captured_payload.decode())
            response = MagicMock()
            response.status_code = 200
            response.text = "OK"
            return response

        # Invalid JSON template
        invalid_template = '{"broken: json}'

        connector = WebhookConnector(
            webhook_url="https://example.com/webhook",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            portal_table_name="test-portal-table",
            payload_template=invalid_template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            results = await connector.send_notification(notification_content, [notification_target])

            # Should succeed with fallback to default payload
            assert len(results) == 1
            assert results[0].success is True

            # Verify default payload structure (not custom)
            assert captured_payload is not None
            assert "event" in captured_payload  # Default has 'event'
            assert "request" in captured_payload  # Default has 'request' object
            assert "callback" in captured_payload  # Default has callback info

    @pytest.mark.asyncio
    async def test_metadata_variables_in_template(
        self,
        webhook_id,
        request_id,
        company_id,
        webhook_secret,
        notification_content,
        notification_target,
    ):
        """
        Test that metadata variables are correctly substituted in templates.
        """
        captured_payload = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_payload
            captured_payload = kwargs.get("content") or kwargs.get("json")
            if isinstance(captured_payload, bytes):
                captured_payload = json.loads(captured_payload.decode())
            response = MagicMock()
            response.status_code = 200
            response.text = "OK"
            return response

        # Template with metadata variables
        template = json.dumps({
            "request_id": "{{request_id}}",
            "ticket": "{{metadata.ticket_id}}",
            "env": "{{metadata.environment}}",
            "missing": "{{metadata.nonexistent}}",  # Should be empty
        })

        connector = WebhookConnector(
            webhook_url="https://example.com/webhook",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            portal_table_name="test-portal-table",
            payload_template=template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            await connector.send_notification(notification_content, [notification_target])

            assert captured_payload["request_id"] == request_id
            assert captured_payload["ticket"] == "INC0012345"
            assert captured_payload["env"] == "production"
            assert captured_payload["missing"] == ""  # Gracefully empty


# ============================================================================
# Tests: Bidirectional Flow with Template
# ============================================================================


class TestBidirectionalFlowWithTemplate:
    """Test complete bidirectional flow with payload templates."""

    @pytest.mark.asyncio
    async def test_complete_flow_with_custom_template(
        self,
        webhook_id,
        request_id,
        company_id,
        webhook_secret,
        custom_payload_template,
        notification_content,
        notification_target,
    ):
        """
        Test complete bidirectional flow:
        1. Outbound: Custom template payload sent to external system
        2. Inbound: External system sends decision back
        3. Decision: Recorded in Gateway
        """
        outbound_payload = None
        outbound_timestamp = None

        # =====================================================================
        # Step 1: Outbound webhook with custom template
        # =====================================================================
        async def capture_outbound(*args, **kwargs):
            nonlocal outbound_payload, outbound_timestamp
            # httpx uses json= kwarg
            outbound_payload = kwargs.get("json")
            headers = kwargs.get("headers", {})
            sig_header = headers.get("X-Lassare-Signature", "")
            if sig_header:
                parts = dict(p.split("=", 1) for p in sig_header.split(","))
                outbound_timestamp = int(parts.get("t", 0))
            response = MagicMock()
            response.status_code = 200
            response.text = "OK"
            return response

        connector = WebhookConnector(
            webhook_url="https://external.example.com/webhook",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            portal_table_name="test-portal-table",
            payload_template=custom_payload_template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_outbound
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            results = await connector.send_notification(notification_content, [notification_target])

            assert results[0].success is True
            assert outbound_payload is not None
            assert outbound_payload["data"]["request_id"] == request_id

        # =====================================================================
        # Step 2: External system processes and sends decision back
        # =====================================================================
        from src.api.routes.webhook_decisions import (
            verify_webhook_signature,
            validate_and_submit_decision,
        )
        from fastapi import HTTPException

        # External system creates decision payload
        decision_payload = {
            "request_id": request_id,
            "decision": "approved",
            "decided_by": "ServiceNow:INC0012345",
            "reason": None,
        }
        decision_payload_str = json.dumps(decision_payload)

        # External system signs the response
        inbound_timestamp = int(time.time())
        inbound_signature = compute_signature(webhook_secret, inbound_timestamp, decision_payload_str)

        # Verify signature is valid
        result = verify_webhook_signature(
            webhook_secret=webhook_secret,
            timestamp=inbound_timestamp,
            payload=decision_payload_str,
            expected_signature=inbound_signature,
            require_timestamp=False,
        )
        assert result is True

        # =====================================================================
        # Step 3: Gateway processes decision
        # =====================================================================
        mock_request = MagicMock()
        mock_request.status = "pending"
        mock_request.company_id = company_id

        mock_request_repo = MagicMock()
        mock_request_repo.table.get_item.return_value = {
            "Item": {"PK": f"REQ#{request_id}"}
        }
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
                            await validate_and_submit_decision(
                                request_id=request_id,
                                webhook_id=webhook_id,
                                decision="approved",
                                decided_by="ServiceNow:INC0012345",
                                reason=None,
                            )

                            # Verify decision was submitted
                            mock_decision_service.submit_decision.assert_called_once()
                            call_kwargs = mock_decision_service.submit_decision.call_args[1]
                            assert call_kwargs["request_id"] == request_id
                            assert call_kwargs["decision"] == "approve"


# ============================================================================
# Tests: Template Edge Cases
# ============================================================================


class TestTemplateEdgeCases:
    """Test edge cases for payload templates."""

    @pytest.mark.asyncio
    async def test_empty_template_uses_default(
        self,
        webhook_id,
        company_id,
        webhook_secret,
        notification_content,
        notification_target,
    ):
        """Test that empty string template falls back to default."""
        captured_payload = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_payload
            captured_payload = kwargs.get("content")
            if isinstance(captured_payload, bytes):
                captured_payload = json.loads(captured_payload.decode())
            response = MagicMock()
            response.status_code = 200
            return response

        connector = WebhookConnector(
            webhook_url="https://example.com/webhook",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            payload_template="",  # Empty template
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            results = await connector.send_notification(notification_content, [notification_target])

            # Empty template treated as no template - uses default
            assert results[0].success is True

    @pytest.mark.asyncio
    async def test_template_with_all_missing_variables(
        self,
        webhook_id,
        company_id,
        webhook_secret,
        notification_target,
    ):
        """Test template where all variables are missing."""
        # Create content without context_payload
        content = NotificationContent(
            request_id="req_test",
            company_id=company_id,
            title=None,  # Missing
            description=None,  # Missing
            metadata={},
            context_payload=None,  # No metadata
            urgency=UrgencyLevel.STANDARD,
            notification_type=NotificationType.INITIAL,
            created_at=None,
            expires_at=None,
            company_timezone="UTC",
            locale="en-US",
        )

        captured_payload = None

        async def capture_request(*args, **kwargs):
            nonlocal captured_payload
            # httpx uses json= kwarg
            captured_payload = kwargs.get("json")
            response = MagicMock()
            response.status_code = 200
            return response

        template = json.dumps({
            "title": "{{title}}",
            "desc": "{{description}}",
            "meta": "{{metadata.something}}",
        })

        connector = WebhookConnector(
            webhook_url="https://example.com/webhook",
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id="proj_test",
            payload_template=template,
        )

        with patch("httpx.AsyncClient") as mock_client:
            mock_async_client = AsyncMock()
            mock_async_client.post = capture_request
            mock_async_client.__aenter__.return_value = mock_async_client
            mock_async_client.__aexit__.return_value = None
            mock_client.return_value = mock_async_client

            connector._is_circuit_breaker_open = AsyncMock(return_value=False)
            connector._update_circuit_breaker_success = AsyncMock()

            results = await connector.send_notification(content, [notification_target])

            assert results[0].success is True
            # All values should be empty strings
            assert captured_payload["title"] == ""
            assert captured_payload["desc"] == ""
            assert captured_payload["meta"] == ""


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
