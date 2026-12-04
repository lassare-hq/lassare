# Decision Callbacks Guide

**Last Updated**: 2026-03-06
**Status**: Current

---

**Real-time decision notifications to any endpoint**

---

## Overview

Lassare provides multiple ways to know when a decision is made:

| Method | Use Case | Recommended |
|--------|----------|-------------|
| **SDK Blocking** | `pause_for_human()` blocks until decision - simplest for agents | ✅ **Recommended** |
| **Decision Callbacks** | Per-request notification to any URL when decision is made | ✅ Good for async |

**For Agents**: SDK blocking is simplest - just call `pause_for_human()` and wait for the result. The SDK uses WebSocket for instant decision delivery.

**For Async Workflows**: Use decision callbacks to notify external systems (logging, orchestrators, etc.).

**Note**: This guide is about receiving decision notifications. For external system approvers (ServiceNow, Jira), see [System Approvers Guide](system-approvers.md).

---

## Decision Callbacks

When creating a pause request, include `callbackUrl` to receive a notification when a decision is made or the request expires. This can notify any endpoint - your agent, a logging system, a workflow orchestrator, etc.

### 1. Create Request with Callback

```python
from lassare import LassareClient, PauseRequest

client = LassareClient(api_key="lsk_your_api_key")

response = client.pause_for_human(
    PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_production_deploys",
        payload={
            "service": "payment-api",
            "version": "2.0.0",
            "commit": "abc123"
        },
        title="Deploy to Production?",
        description="Deploy v2.0.0 to production environment",
        callback_url="https://agent.example.com/lassare-callback",
        callback_secret="your-secret-for-hmac-verification",  # Optional but recommended
        callback_events=["decided", "expired"]  # Default: both
    )
)

# Agent can now wait for callback OR poll
request_id = response.request_id
```

### 2. Implement Callback Endpoint

```python
from flask import Flask, request
import hmac
import hashlib
import json

app = Flask(__name__)
CALLBACK_SECRET = "your-secret-for-hmac-verification"

@app.post('/lassare-callback')
def handle_callback():
    # Step 1: Verify signature (if callback_secret was provided)
    signature = request.headers.get('X-Lassare-Signature')
    payload = request.json

    if CALLBACK_SECRET and not verify_signature(payload, signature, CALLBACK_SECRET):
        return {'error': 'Invalid signature'}, 401

    # Step 2: Handle event
    event = payload['event']

    if event == 'request.decided':
        decision = payload['decision']  # 'approved' or 'rejected'
        context = payload['request']['payload']  # Your original payload
        decided_by = payload['decidedBy']
        comment = payload.get('comment')

        print(f"Request {decision} by {decided_by}")
        print(f"Original context: {context}")

        # Resume agent execution based on decision
        if decision == 'approved':
            proceed_with_deployment(context)
        else:
            abort_deployment(context, comment)

    elif event == 'request.expired':
        context = payload['request']['payload']
        print(f"Request expired without decision")
        handle_timeout(context)

    return {'status': 'ok'}

def verify_signature(payload, signature, secret):
    """Verify HMAC-SHA256 signature."""
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature or '', expected)
```

---

## Callback Payload Format

### request.decided Event

```json
{
  "event": "request.decided",
  "timestamp": "2025-10-28T10:05:00Z",
  "request": {
    "requestId": "req_abc123",
    "companyId": "comp_123",
    "projectId": "proj_456",
    "title": "Deploy to Production?",
    "description": "Deploy v2.0.0 to production environment",
    "urgency": "standard",
    "status": "approved",
    "contextPayload": {
      "service": "payment-api",
      "version": "2.0.0",
      "commit": "abc123"
    }
  },
  "decision": "approved",
  "decidedBy": "user@example.com",
  "decidedAt": "2025-10-28T10:05:00Z",
  "comment": "Approved for deployment",
  "notificationHistory": [
    {"channel": "slack", "recipientId": "U1234567890"},
    {"channel": "email", "recipientId": "user@example.com"}
  ]
}
```

### request.expired Event

```json
{
  "event": "request.expired",
  "timestamp": "2025-10-28T12:30:00Z",
  "request": {
    "requestId": "req_abc123",
    "companyId": "comp_123",
    "projectId": "proj_456",
    "title": "Deploy to Production?",
    "description": "Deploy v2.0.0 to production environment",
    "urgency": "standard",
    "status": "expired",
    "contextPayload": {
      "service": "payment-api",
      "version": "2.0.0",
      "commit": "abc123"
    }
  },
  "reason": "timeout",
  "expiredAt": "2025-10-28T12:30:00Z",
  "notificationHistory": [
    {"channel": "slack", "recipientId": "U1234567890"}
  ]
}
```

**Key Fields**:
- `contextPayload`: Your original payload from `POST /v1/pause` - so you know what was approved
- `decision`: `approved` or `rejected`
- `decidedBy`: Email or Slack user ID of the person who made the decision
- `comment`: Rejection reason (always present for rejections, optional for approvals)
- `notificationHistory`: Which channels were notified

### Notification History Format

The `notificationHistory` array contains entries for each approver who was successfully notified. Each entry includes:

| Field | Description |
|-------|-------------|
| `channel` | Notification channel: `email`, `slack`, or `webhook` |
| `recipientId` | Channel-specific identifier (see below) |

**Recipient ID Formats by Channel**:

| Channel | Format | Example |
|---------|--------|---------|
| `email` | Email address | `user@example.com` |
| `slack` | Slack user ID | `U1234567890` |
| `webhook` | Webhook ID | `webhook_abc123` |

> **Note**: Slack uses internal user IDs (format: `U` followed by alphanumeric characters) rather than email addresses or display names. This is the native Slack identifier and is useful for audit trails and debugging. To map a Slack user ID to a human-readable name, use the [Slack API's users.info method](https://api.slack.com/methods/users.info).

---

## HMAC Signature Verification

If you provide `callback_secret`, Lassare signs all callbacks with HMAC-SHA256.

### Why Verify Signatures?

- **Spoofing Prevention**: Ensure callbacks are from Lassare, not attackers
- **Tampering Detection**: Detect payload modifications
- **Security**: Never process unverified callbacks in production

### Verification Examples

**Python**:
```python
import hmac
import hashlib
import json

def verify_signature(payload: dict, signature: str, secret: str) -> bool:
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature or '', expected)
```

**Node.js**:
```javascript
import crypto from 'crypto';

function verifySignature(payload, signature, secret) {
  const payloadJson = JSON.stringify(payload);
  const expected = crypto
    .createHmac('sha256', secret)
    .update(payloadJson)
    .digest('hex');
  return crypto.timingSafeEqual(
    Buffer.from(signature || ''),
    Buffer.from(expected)
  );
}
```

---

## SDK Blocking (Recommended)

The simplest approach is to use the SDK's blocking `pause_for_human()` method:

```python
from lassare import LassareClient, PauseRequest

client = LassareClient(api_key="your-api-key")

with client:
    # This blocks until a decision is made - no polling needed!
    decision = client.pause_for_human(PauseRequest(
        title="Deploy to Production?",
        payload={"version": "2.0.0"},
        policy_id="default"
    ))

    if decision.status == "approved":
        print("Approved! Proceeding...")
    elif decision.status == "rejected":
        print(f"Rejected: {decision.comment}")
    else:
        print("Request expired without decision")
```

The SDK uses WebSocket internally for instant decision delivery - no polling required.

---

## Callback Delivery & Retries

### Timeout
Callbacks have a **30-second timeout**. Return 200 OK quickly and process asynchronously if needed.

### Retry Schedule
If your endpoint is unreachable or returns an error:

| Attempt | Delay |
|---------|-------|
| 1 | Immediate |
| 2 | 5 seconds |
| 3 | 15 seconds |
| 4 | 45 seconds |

After 4 failed attempts, the callback is logged and no further retries occur.

### Best Practices

1. **Return 200 OK immediately** - Process in background
2. **Implement idempotency** - Use `requestId` to deduplicate
3. **Log all callbacks** - For debugging
4. **Verify signatures** - Always in production

---

## Webhook Approvers (External System Integration)

**Note**: This section describes webhook approvers (external systems that ACT as approvers). For complete details, see [Webhook Approvers Guide](system-approvers.md).

### Quick Overview

Lassare has **two approver types**:

1. **Person Approvers**: Humans with Email and/or Slack channels
2. **System Approvers (Webhook)**: External systems that receive approval requests via webhook

Webhook approvers are System Approvers that reference a webhook configuration.

### How Webhook Approvers Work

1. You configure a webhook approver in Portal (Approvers → Add Webhook Approver)
2. You assign the webhook approver to a policy
3. When your agent calls `pause_for_human()` with that policy:
   - Lassare sends the approval request TO the external system via webhook
   - External system runs its workflow (creates ticket, routes to humans, etc.)
   - External system calls `POST /v1/decision` when decision is made

### Use Cases

- **ServiceNow Integration**: Route approvals through IT support ticket system
- **Jira Integration**: Create approval tickets in Jira
- **Custom Approval Systems**: Build your own approval UI/workflow
- **Policy Engines**: Auto-approve based on OPA rules or ML models

**Full Guide**: See [Webhook Approvers Guide](system-approvers.md) for complete setup instructions.

---

## Support

Need help with callbacks?

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **Documentation**: [docs.lassare.com](https://docs.lassare.com)
