# API Reference

**Last Updated**: 2026-03-06
**Status**: Current

---

**Complete SDK and API reference documentation**

---

## Authentication

All SDK connections and API requests require an API key:

```python
# Python
client = LassareClient(api_key="lsk_your_api_key")
```

```typescript
// JavaScript
const client = new LassareClient({ apiKey: 'lsk_your_api_key' });
```

Get your API key from the [Lassare Portal](https://portal.lassare.com) under **Settings** > **API Keys**.

---

## pause_for_human()

The primary SDK method. Creates an approval request and **blocks until a decision is made** (or the request expires/times out).

### Parameters

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `project_id` / `projectId` | string | **Yes** | Project identifier from Portal |
| `policy_id` / `policyId` | string | No | Policy ID from Portal's Approver Directory. If omitted, uses project's default policy. |
| `payload` | object | **Yes** | Decision context data shown to approvers (max 100KB) |
| `title` | string | No | Brief title (max 100 chars) |
| `description` | string | No | Detailed description (max 500 chars) |
| `urgency` | string | No | **Override only.** Each policy has a default urgency configured in Portal. Pass `critical`, `standard`, or `extended` here only to override the policy default for this specific request. If omitted, uses policy default (or `standard` if no policy default is set). See [Urgency Timing](#urgency-timing). |
| `metadata` | object | No | Custom metadata (max 5 key-value pairs) |
| `pii_fields` / `piiFields` | array | No | Field names in `payload` to redact as PII |
| `callback_url` / `callbackUrl` | string | No | URL to receive decision notifications (see [Decision Callbacks](../guides/webhooks.md)) |
| `callback_secret` / `callbackSecret` | string | No | HMAC secret for callback signature verification |
| `callback_events` / `callbackEvents` | array | No | Events to receive: `["decided", "expired"]` |

### Return Value

The method returns a decision object:

| Field | Type | Description |
|-------|------|-------------|
| `request_id` / `requestId` | string | Unique request identifier |
| `status` | string | `approved`, `rejected`, or `expired` |
| `decided_by` / `decidedBy` | string | Email of decision maker (null if expired) |
| `comment` | string | Comment from approver (always present for rejections) |
| `decided_at` / `decidedAt` | string | ISO 8601 timestamp of decision |

### Example

```python
from lassare import LassareClient, PauseRequest, RequestStatus

client = LassareClient(api_key="lsk_your_api_key")

with client:
    decision = client.pause_for_human(
        PauseRequest(
            project_id="proj_456",
            policy_id="pol_high_value",
            payload={
                "version": "2.0.0",
                "environment": "production",
                "action": "deploy"
            },
            title="Deploy to production",
            description="Deploy version 2.0.0 to production environment",
            # urgency uses policy default; override with urgency=Urgency.CRITICAL if needed
            callback_url="https://agent.example.com/webhook",  # Optional
            callback_secret="secret_abc123",
        )
    )

    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {decision.decided_by}")
    elif decision.status == RequestStatus.REJECTED:
        print(f"Rejected: {decision.comment}")
    else:
        print("Request expired without decision")
```

---

## Urgency Timing

Each urgency level defines a timeout window with automatic reminder and escalation notifications:

| Urgency | Expiry | Reminder | Escalation |
|---------|--------|----------|------------|
| `critical` | 15 min | None | 7.5 min (50%) |
| `standard` | 2.5 hrs | 75 min (50%) | 2 hrs (80%) |
| `extended` | 48 hrs | 24 hrs (50%) | 38 hrs (80%) |

**Timeline behavior**:
- **Critical urgency**: No reminder (window too short). Escalation at 50% gives escalation approvers time to respond before expiry.
- **Standard/Extended**: Reminder at 50%, escalation at 80% of the expiry window.
- **Expiry**: At 100%, the request expires and triggers an `expired` callback (if configured)

**Note**: Reminder and escalation approvers are configured in Portal via policy settings.

### Request Statuses

A request progresses through these statuses:

| Status | Description |
|--------|-------------|
| `pending` | Waiting for human decision. Notification has been sent to approvers. |
| `approved` | Request was approved by an approver. |
| `rejected` | Request was rejected by an approver. |
| `expired` | Timeout reached without a decision. Approvers were notified but did not respond. |
| `failed` | Timeout reached and delivery was blocked. Approvers never received the notification. |
| `cancelled` | Request was cancelled by an administrator. |

**Status Transitions**:
- `pending` -> `approved` (decision submitted)
- `pending` -> `rejected` (decision submitted)
- `pending` -> `expired` (timeout reached)
- `pending` -> `failed` (all delivery failed, no escalation)
- `pending` -> `cancelled` (admin cancelled)

**Handling `failed` Status**:
A request enters `failed` status when the timeout is reached but delivery was blocked - meaning approvers never received the notification. This differs from `expired`, where approvers were notified but didn't respond.

Common causes:
- Circuit breaker opened for webhook-based System Approvers
- All notification channels failed (email bounced, Slack workspace unreachable)
- Escalation was not configured or also failed

**Key difference**:
- `expired` = "Approvers saw it but didn't respond in time"
- `failed` = "Approvers never got the notification"

Check your approver configuration and channel verification status in the Portal.

---

## Decision Callback Format

When you provide `callback_url` in your request, Lassare sends HTTP POST to that URL when decisions are made or requests expire. This is **optional** - for most agents, SDK blocking is sufficient.

**Headers**:
```
Content-Type: application/json
X-Lassare-Signature: <hmac_hex_digest>
```

**Decision Callback Body**:
```json
{
  "event": "request.decided",
  "timestamp": "2025-10-28T10:05:00Z",
  "request": {
    "requestId": "req_abc123",
    "projectId": "proj_456",
    "title": "Deploy to production",
    "description": "Deploy version 2.0.0",
    "urgency": "standard",
    "status": "approved",
    "payload": {
      "version": "2.0.0",
      "environment": "production",
      "action": "deploy"
    }
  },
  "decision": "approved",
  "decidedBy": "user@example.com",
  "decidedAt": "2025-10-28T10:05:00Z",
  "comment": "Approved for deployment",
  "notificationHistory": [
    {"channel": "slack", "recipientId": "U1234567890", "sentAt": "2025-10-28T10:00:05Z"}
  ]
}
```

**Note**: The `comment` field is always present for rejections (mandatory rejection reason) and optionally present for approvals.

**Expiry Callback Body**:
```json
{
  "event": "request.expired",
  "timestamp": "2025-10-28T12:30:00Z",
  "request": {
    "requestId": "req_abc123",
    "projectId": "proj_456",
    "title": "Deploy to production",
    "description": "Deploy version 2.0.0",
    "urgency": "standard",
    "status": "expired",
    "payload": {
      "version": "2.0.0",
      "environment": "production",
      "action": "deploy"
    }
  },
  "reason": "timeout",
  "expiredAt": "2025-10-28T12:30:00Z",
  "notificationHistory": [
    {"channel": "slack", "recipientId": "U1234567890", "sentAt": "2025-10-28T10:00:05Z"}
  ]
}
```

**HMAC Verification** (Python):
```python
import hmac
import hashlib
import json

def verify_callback(payload, signature, secret):
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature or '', expected)
```

See [Callbacks Guide](../guides/webhooks.md) for complete implementation examples.

---

## Error Responses

### 400 Bad Request
```json
{
  "error": "VALIDATION_ERROR",
  "message": "Request validation failed",
  "details": [
    {
      "field": "urgency",
      "message": "Must be one of: critical, standard, extended"
    }
  ]
}
```

### 401 Unauthorized
```json
{
  "error": "UNAUTHORIZED",
  "message": "Invalid or missing API key"
}
```

### 404 Not Found
```json
{
  "error": "NOT_FOUND",
  "message": "Decision request not found"
}
```

### 409 Conflict
```json
{
  "error": "REQUEST_ALREADY_DECIDED",
  "message": "Decision already submitted by user@example.com at 2025-10-28T10:05:00Z"
}
```

### 429 Too Many Requests
```json
{
  "error": "RATE_LIMIT_EXCEEDED",
  "message": "Rate limit exceeded. Try again in 30 seconds.",
  "retryAfter": 30
}
```

---

## Policy-Based Routing

Use policies to define which approvers handle requests and configure escalation behavior.

### What is a Policy?

A **Policy** defines:
- **Approvers**: Who can approve/reject requests
- **Urgency**: Timeout behavior (critical, standard, extended)
- **Escalation**: Secondary approvers if primary doesn't respond

### Creating Policies

Policies are managed in the [Lassare Portal](https://portal.lassare.com):

1. Navigate to **Projects** > Select your project
2. Click **Policies** tab
3. Click **Create Policy**
4. Configure approvers, urgency, and escalation
5. Copy the `policyId` for use in SDK calls

### Using Policies in SDK Calls

Include `policy_id` in your request to specify which policy to use:

```python
decision = client.pause_for_human(PauseRequest(
    project_id="proj_456",
    policy_id="pol_high_value",
    payload={
        "amount": 150000,
        "currency": "USD",
        "recipient": "vendor_xyz"
    },
    title="Large transaction approval"
))
```

**Default Policy Fallback**: If you omit `policy_id`, Lassare will use the project's default policy (if configured). This is useful for simple workflows where you only need one approval process per project.

```python
# Uses project's default policy
decision = client.pause_for_human(PauseRequest(
    project_id="proj_456",
    payload={
        "action": "deploy",
        "environment": "production"
    },
    title="Production deployment"
))
```

### Policy-Based Approver Resolution

Approvers are resolved via policies with the following precedence:

1. **Specified `policy_id`** - Uses the policy you explicitly provide in the request
2. **Default policy** - If `policy_id` is omitted, uses the project's default policy (must be configured in Portal)
3. If no policy is found or the policy has no approvers, the request fails with a 400 error

**Note**: All approver routing must be configured via Portal policies for centralized management and audit trails.

### Example: Different Policies for Different Scenarios

```python
from lassare import LassareClient, PauseRequest, Urgency

client = LassareClient(api_key="lsk_your_api_key")

with client:
    # Low-value transactions — uses pol_standard's default urgency
    client.pause_for_human(
        PauseRequest(
            project_id="proj_payments",
            policy_id="pol_standard",
            payload={"amount": 500, "currency": "USD"},
            title="Approve $500 payment"
        )
    )

    # High-value transactions — override policy urgency for this request
    client.pause_for_human(
        PauseRequest(
            project_id="proj_payments",
            policy_id="pol_high_value",
            payload={"amount": 150000, "currency": "USD"},
            title="Approve $150,000 payment",
            urgency=Urgency.CRITICAL  # Override: 15-min timeout instead of policy default
        )
    )
```

---

## Real-Time Decision Delivery

The Lassare SDKs use WebSocket connections to deliver decisions to your agent in real-time (< 100ms latency):

- **Instant delivery**: Decisions arrive the moment they're made
- **No polling**: SDK maintains a persistent connection
- **Simple API**: Just call `pause_for_human()` and wait for the result

```python
# SDK uses WebSocket internally - decisions arrive instantly
decision = client.pause_for_human(request)  # Returns as soon as decision is made
```

---

## Next Steps

- [Getting Started](../getting-started/quickstart.md)
- [Python SDK](../sdks/python.md)
- [JavaScript SDK](../sdks/javascript.md)
- [Decision Callbacks Guide](../guides/webhooks.md)
