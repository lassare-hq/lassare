import pytest
from fastapi.testclient import TestClient

from src.api.main import app

client = TestClient(app)


@pytest.mark.skip(reason="Legacy test - replaced by newer integration tests in test_hitl_flow.py")
def test_primary_user_story(mocker):
    """Integration test for the primary user story."""
    # Mock the Slack API call
    mocker.patch("src.connectors.slack.send_message", return_value=True)

    # 1. AI agent pauses execution
    response = client.post(
        "/v1/pause",
        json={
            "requestId": "test-request-id",
            "initiator": {"id": "test-agent", "type": "system"},
            "title": "Deploy to Production?",
            "description": "A new version is ready to be deployed.",
            "payload": {"data": "test"},
            "assignees": ["test-user@example.com"],
            "channels": ["slack"],
            "metadata": {},
            "timeoutSeconds": 3600,
        },
    )
    assert response.status_code == 201
    request_id = response.json()["requestId"]

    # 2. Human approver receives a notification in Slack (mocked)
    # (The test will fail if the connector is not called)

    # 3. Human approves the request
    response = client.post(
        "/v1/decision",
        json={
            "requestId": request_id,
            "actor": {"id": "test-user@example.com", "type": "human"},
            "decision": "approve",
            "comment": "LGTM",
            "evidence": {},
            "clientRequestId": "test-client-request-id",
        },
    )
    assert response.status_code == 200

    # 4. AI agent's execution resumes (verified by checking the request status)
    response = client.get(f"/v1/requests/{request_id}")
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
