# Python SDK

**Last Updated**: 2026-03-24
**Status**: Current

---

**Official Python client library for Lassare Gateway**

**The SDK is designed to BLOCK agent execution until a human decision is made.**
This is the core purpose of Lassare - forcing agents to stop and wait for approval.

---

## Installation

```bash
pip install lassare[websocket]
```

**Requirements**: Python 3.11+

> **Note**: The SDK uses WebSocket for instant decision delivery (< 100ms latency). The `[websocket]` extra is required.

---

## Quick Start

```python
from lassare import LassareClient, PauseRequest, RequestStatus

# Initialize client with API key
client = LassareClient(
    api_key="lsk_your_api_key"  # API key from Portal
)

# Connect to WebSocket (optional - auto-connects on first call)
with client:
    # This call BLOCKS until a human approves, rejects, or the request expires
    decision = client.pause_for_human(
        PauseRequest(
            project_id="proj_abc123",
            policy_id="pol_xyz789",
            payload={"amount": 50000, "destination": "new_account"},
            title="Approve large transaction",
            description="User requested withdrawal of $50,000 to new account",
        )
    )

    # Code only reaches here AFTER human decision
    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {decision.decided_by}")
        execute_transaction()
    elif decision.status == RequestStatus.REJECTED:
        print(f"Rejected: {decision.comment}")
        cancel_transaction()
    else:  # EXPIRED
        print("Request expired without decision")
        handle_timeout()
```

---

## Client Initialization

### LassareClient

```python
from lassare import LassareClient

client = LassareClient(
    api_key="lsk_your_api_key",  # Required: API key from Portal
    ws_url="wss://ws.lassare.com"  # Optional: WebSocket URL (default: production)
)
```

**Parameters**:
- `api_key` (str, required): API key from the Lassare Portal
- `ws_url` (str, optional): WebSocket URL (default: `wss://ws.lassare.com`)
- `heartbeat_interval` (float, optional): Heartbeat interval in seconds (default: 30)

**Context Manager Support** (recommended):
```python
with LassareClient(api_key="lsk_your_api_key") as client:
    response = client.pause_for_human(...)
    # WebSocket automatically disconnected on exit
```

**Manual Connection**:
```python
client = LassareClient(api_key="lsk_your_api_key")
client.connect()  # Explicit connect
# ... use client ...
client.disconnect()  # Explicit disconnect
```

---

## Methods

### pause_for_human()

**BLOCKS** agent execution until a human decision is made. This is the primary method for requesting human approval.

```python
from lassare import PauseRequest, Urgency, DecisionTimeoutError

# This call BLOCKS until decision is made
decision = client.pause_for_human(
    PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_xyz789",
        payload={"version": "2.0.0", "env": "prod"},
        title="Deploy to production",
        description="Deploy version 2.0.0",
        # urgency uses policy default; override with urgency=Urgency.CRITICAL if needed
    ),
    timeout=300  # Optional: max 5 minutes, then raise DecisionTimeoutError
)

# Code only reaches here AFTER human decision
if decision.status == RequestStatus.APPROVED:
    execute_deployment()
```

**Parameters**:
- `request` (PauseRequest, required): The approval request details
- `timeout` (float, optional): Maximum seconds to wait (default: None = wait until expiry)

**PauseRequest Fields**:
- `project_id` (str, required): Project identifier from Portal
- `policy_id` (str, optional): Policy ID from Portal's Approver Directory
- `payload` (dict, required): Decision context data (max 100KB)
- `title` (str, optional): Brief title (max 100 chars)
- `description` (str, optional): Detailed description (max 500 chars)
- `urgency` (Urgency, optional): CRITICAL, STANDARD (default), or EXTENDED
- `metadata` (dict, optional): Display metadata (max 5 key-value pairs)
- `pii_fields` (list[str], optional): Field names in payload to redact as PII
- `callback_url` (str, optional): Agent webhook URL for notifications
- `callback_secret` (str, optional): HMAC secret for callback verification
- `callback_events` (list, optional): Events to receive: `["decided", "expired"]`

**Returns (DecisionResponse)** - the final decision:
```python
DecisionResponse(
    request_id="req_abc123",
    status=RequestStatus.APPROVED,  # APPROVED, REJECTED, EXPIRED, CANCELLED, or FAILED
    created_at="2025-10-28T10:00:00Z",
    expires_at="2025-10-28T12:30:00Z",
    decided_by="user@example.com",
    decided_at="2025-10-28T10:05:00Z",
    comment="Approved for deployment"
)
```

**Raises**:
- `DecisionTimeoutError`: If timeout is reached before decision
- `LassareError`: If API request fails

---

### create_approval_request()

Creates a decision request **WITHOUT blocking** (advanced use case).

Use this when you need to create a request and return immediately. Check status later with `get_request_status()`.

```python
# Creates request but does NOT block (returns immediately)
response = client.create_approval_request(
    PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_xyz789",
        payload={"amount": 50000},
        title="Approve transaction",
    )
)

# Response has status="pending" and request_id
print(f"Created request: {response.request_id}")

# Do other SAFE work (logging, cleanup, etc.)
log_pending_approval(response.request_id)

# Later, check status when ready to proceed
status = client.get_request_status(response.request_id)
if status.status == RequestStatus.APPROVED:
    execute_transaction()
elif status.status == RequestStatus.PENDING:
    # Still waiting for decision
    pass
```

**Returns (DecisionResponse)**:
- `request_id`: The request identifier
- `status`: Initial status (PENDING)
- `expires_at`: When the request will expire

**Note**: For blocking behavior (wait until decision), use `pause_for_human()` instead.

---

### get_request_status()

Retrieve the current status of a decision request.

```python
status = client.get_request_status("req_abc123")
```

**Parameters**:
- `request_id` (str, required): Request ID from pause_for_human()

**Returns (DecisionResponse)**:
```python
DecisionResponse(
    request_id="req_abc123",
    status=RequestStatus.APPROVED,  # PENDING, APPROVED, REJECTED, EXPIRED, CANCELLED, FAILED
    created_at="2025-10-28T10:00:00Z",
    expires_at="2025-10-28T12:30:00Z",
    decision="approved",
    decided_by="user@example.com",
    decided_at="2025-10-28T10:05:00Z",
    comment="Approved for deployment"
)
```

---

### cancel_request()

Cancel a pending approval request. Use this when the underlying operation is no longer relevant (e.g., user cancelled, data changed, agent error).

```python
cancelled = client.cancel_request("req_abc123")
if cancelled:
    print("Request cancelled successfully")
```

**Parameters**:
- `request_id` (str, required): Request ID to cancel

**Returns**: `bool` - True if cancelled successfully, False otherwise

**Use Cases**:
- User cancelled the underlying operation (e.g., order cancelled)
- Data changed making approval irrelevant (e.g., amount dropped below threshold)
- Agent made a mistake and wants to cancel before approval
- Agent shutting down gracefully

**Note**: Only pending requests can be cancelled. Already decided, expired, or failed requests cannot be cancelled.

---

## Error Handling

The SDK raises `LassareError` exceptions for API errors:

```python
from lassare import LassareClient, LassareError, PauseRequest

client = LassareClient(api_key="lsk_your_api_key")

try:
    with client:
        response = client.pause_for_human(
            PauseRequest(
                project_id="proj_abc123",
                policy_id="pol_xyz789",
                payload={"action": "deploy"},
                title="Deploy to production"
            )
        )
except AuthenticationError:
    print("Invalid API key")
except WebSocketError as e:
    print(f"Error: {e}")
    print(f"Error code: {e.error_code}")
```

**Common Errors**:
- `AuthenticationError`: Invalid or missing API key
- `DecisionTimeoutError`: SDK timeout reached before decision
- `ConnectionError`: WebSocket connection failed or lost
- `WebSocketError`: General WebSocket error (base class)

---

## Blocking Behavior

The SDK **blocks by default** using WebSocket for instant decision delivery (< 100ms latency).

### With Timeout

```python
from lassare import DecisionTimeoutError

try:
    # Block for max 5 minutes (300 seconds)
    decision = client.pause_for_human(request, timeout=300)
except DecisionTimeoutError as e:
    print(f"No decision after {e.timeout_seconds}s")
    # Handle timeout (request may still be pending)
```

### Without Timeout (Wait Until Expiry)

```python
# Block until decision or request expiry (based on urgency level)
decision = client.pause_for_human(request)
# Will wait up to: 15min (CRITICAL), 2.5hr (STANDARD), or 48hr (EXTENDED)
```

---

## Using Webhooks

For real-time notifications, register a webhook:

```python
# In your PauseRequest
response = client.pause_for_human(
    PauseRequest(
        ...
        callback_url="https://agent.example.com/webhook",
        callback_secret="secret_abc123",
        callback_events=["decided", "expired"]
    )
)

# Your agent's webhook endpoint
from flask import Flask, request as flask_request
import hmac
import hashlib
import json

app = Flask(__name__)

@app.post("/webhook")
def handle_decision():
    # Verify HMAC signature
    signature = flask_request.headers.get('X-Lassare-Signature')
    payload = flask_request.json

    if not verify_signature(payload, signature, "secret_abc123"):
        return {"error": "Invalid signature"}, 401

    # Handle decision
    if payload['event'] == 'decided':
        if payload['decision'] == 'approved':
            print("✅ Approved! Resuming execution...")
            # Resume your agent
        else:
            print("❌ Rejected. Aborting...")
    elif payload['event'] == 'expired':
        print("⏰ Expired! Handling timeout...")

    return {"status": "ok"}

def verify_signature(payload, signature, secret):
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = 'sha256=' + hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(signature, expected)
```

---

## Examples

### Example 1: Production Deployment

```python
from lassare import LassareClient, PauseRequest, Urgency, RequestStatus

client = LassareClient(api_key="lsk_your_api_key")

def deploy_to_production(version):
    print(f"Starting deployment of version {version}...")

    # This call BLOCKS until human decision is made
    decision = client.pause_for_human(
        PauseRequest(
            project_id="proj_api",
            policy_id="pol_production_deploys",
            payload={
                "version": version,
                "environment": "production",
                "changes": ["Feature A", "Bug fix B"]
            },
            title=f"Deploy version {version} to production",
            description=f"Deploy API v{version} to production environment",
            urgency=Urgency.CRITICAL  # Override policy default for production deploys
        )
    )

    # Code only reaches here AFTER human decision
    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {decision.decided_by}!")
        execute_deployment(version)
    elif decision.status == RequestStatus.REJECTED:
        print(f"Rejected: {decision.comment or 'N/A'}")
        raise Exception("Deployment rejected")
    else:  # EXPIRED
        print("Approval timeout!")
        raise Exception("Deployment approval timeout")

def execute_deployment(version):
    print(f"Executing deployment of {version}...")
    # Your deployment logic here
```

---

### Example 2: Data Deletion with Webhooks

```python
from lassare import LassareClient, PauseRequest, Urgency

client = LassareClient(api_key="lsk_your_api_key")

def delete_user_data(user_id):
    # Request approval for data deletion
    response = client.pause_for_human(
        PauseRequest(
            project_id="proj_gdpr",
            policy_id="pol_data_deletion",
            payload={
                "user_id": user_id,
                "action": "delete",
                "scope": "all_data"
            },
            title=f"Delete user data for {user_id}",
            description="Irreversible GDPR data deletion request",
            # urgency uses policy default; override if needed
            callback_url="https://agent.example.com/webhook",
            callback_secret="secret_xyz",
            callback_events=["decided"]
        )
    )

    print(f"Deletion request pending: {response.request_id}")
    print("Waiting for webhook callback...")
```

---

## Environment Variables

Set API key via environment variable:

```bash
export LASSARE_API_KEY="lsk_your_api_key"
# WebSocket URL defaults to wss://ws.lassare.com - no need to set
```

```python
import os
from lassare import LassareClient

client = LassareClient(
    api_key=os.getenv('LASSARE_API_KEY'),
    ws_url=os.getenv('LASSARE_WS_URL', 'wss://ws.lassare.com')
)
```

---

## API Reference

For complete API documentation, see:
- [API Reference](../api/reference.md)
- [Interactive Swagger UI](https://api.lassare.com/docs)

---

## Source Code

**GitHub**: [github.com/lassare-hq/lassare-python](https://github.com/lassare-hq/lassare-python)

**License**: MIT

---

## Support

Need help with the Python SDK?

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub Issues**: [github.com/lassare-hq/lassare-python/issues](https://github.com/lassare-hq/lassare-python/issues)
- **Documentation**: [docs.lassare.com](https://docs.lassare.com)
