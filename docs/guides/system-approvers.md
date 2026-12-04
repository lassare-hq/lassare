# Webhook Approvers

**Last Updated**: 2025-12-24
**Status**: Current

---

**Automated approval decisions from external systems**

---

## Overview

Webhook approvers are one of three approver types in Lassare (alongside Email and Slack). They allow external systems (ServiceNow, Jira, custom APIs) to act as automated approvers. Your system can:

1. **Receive** approval requests via webhook
2. **Process** the request using your business logic
3. **Send back** an approval decision to Lassare

This enables fully automated approval workflows integrated with your existing tools.

### When to Use Webhook Approvers

**Approver Types in Lassare**:
- **Email Approvers**: Human approvers via email
- **Slack Approvers**: Human approvers via Slack DM/channel
- **Webhook Approvers**: Automated approvers via external systems (this guide)

**Use webhook approvers when**:

- **ServiceNow Integration**: Route approvals through ServiceNow's approval workflow
- **Jira Integration**: Create approval tickets and auto-approve when resolved
- **Policy Engines**: Automated approval based on OPA, custom rules, or ML models
- **API Gateway**: Use external systems to validate and approve API operations

---

## Quick Start

### 1. Create a Webhook

In the Lassare Portal:

1. Go to **Approvers** → **Add Approver** → Select **Webhook**
2. Configure **Basic Info**:
   - **Name**: `ServiceNow Production`
   - **Description**: Routes approvals through IT support queue
   - **URL**: `https://your-system.com/webhooks/lassare` (HTTPS required)

3. Configure **Authentication**:
   - **Auth Mode**: Choose "Shared Secret" (simple) or "Separate Credentials" (enterprise)
   - **Secret Management**:
     - Option 1: **Generate** - Lassare creates a secure random secret
     - Option 2: **Provide Your Own** - Paste your own secret (min 32 characters)
   - For separate credentials: Configure outbound API key/Bearer token

4. Configure **Payload Template** (Optional - for custom system formatting):
   ```json
   {
     "short_description": "{{description}}",
     "correlation_id": "{{request_id}}",
     "priority": "{{urgency}}",
     "caller_id": "{{agent_id}}"
   }
   ```
   See "Payload Templates" section below for more examples.

5. **Save and Copy Secrets**:
   - **Secret/Callback Secret**: Shown once - save securely!
   - **Callback URL**: `https://api.lassare.com/v1/webhooks/decisions/{webhook_id}`

⚠️ Secrets are shown only once - save them securely!

### Payload Templates

**Custom payload formatting** allows you to match your external system's expected JSON structure.

**Available Variables**:
- `{{request_id}}` - Approval request ID
- `{{company_id}}` - Company ID
- `{{title}}` - Request title
- `{{description}}` - Request description
- `{{urgency}}` - critical | standard | extended
- `{{agent_id}}` - Agent identifier
- `{{created_at}}` - ISO 8601 timestamp
- `{{expires_at}}` - ISO 8601 timestamp
- `{{metadata.custom_field}}` - Access custom metadata

**Example - ServiceNow**:
```json
{
  "short_description": "{{description}}",
  "correlation_id": "{{request_id}}",
  "priority": "{{urgency}}",
  "caller_id": "{{agent_id}}"
}
```

**Example - JIRA**:
```json
{
  "fields": {
    "project": {"key": "APPROVAL"},
    "summary": "{{title}}",
    "description": "{{description}}",
    "priority": {"name": "{{urgency}}"},
    "customfield_10001": "{{request_id}}"
  }
}
```

**Example - Salesforce**:
```json
{
  "Subject": "{{title}}",
  "Description": "{{description}}",
  "Priority": "{{urgency}}",
  "External_ID__c": "{{request_id}}",
  "Status": "New"
}
```

**Default**: If no template is provided, Lassare's standard payload format is used.

### 2. Create a System Approver

In your project settings:

1. Go to **Projects** → **[Your Project]** → **Approvers**
2. Click **Add System Approver**
3. Select your webhook
4. Assign to an approval policy

### 3. Implement Your Webhook Endpoint

**Receive approval requests from Lassare:**

```python
from flask import Flask, request, jsonify
import hmac, hashlib, json

app = Flask(__name__)
WEBHOOK_SECRET = "your-outbound-secret"

@app.post('/webhooks/lassare')
def receive_approval():
    # 1. Verify signature
    body = request.get_data(as_text=True)
    signature = request.headers.get('X-Lassare-Signature', '')

    if not verify_signature(body, signature, WEBHOOK_SECRET):
        return {'error': 'Invalid signature'}, 401

    # 2. Parse request
    data = json.loads(body)
    request_id = data['request']['requestId']
    title = data['request']['title']
    callback_url = data['callback']['url']

    # 3. Make decision (your business logic)
    decision = check_approval_policy(data)

    # 4. Send decision back to Lassare
    send_decision(callback_url, request_id, decision)

    return {'status': 'processed'}, 200

def verify_signature(body, signature_header, secret):
    """Verify HMAC-SHA256 signature from Lassare."""
    parts = dict(p.split('=') for p in signature_header.split(','))
    timestamp = int(parts.get('t', 0))
    expected_sig = parts.get('v1', '')

    # Compute signature
    signed = f"{timestamp}.{body}"
    computed = hmac.new(
        secret.encode('utf-8'),
        signed.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(computed, expected_sig)
```

### 4. Send Decision Back to Lassare

**Send approval decision:**

```python
import requests, hmac, hashlib, json, time

def send_decision(callback_url, request_id, decision, reason=None):
    """
    Send approval decision to Lassare.

    Args:
        callback_url: Callback URL from Lassare webhook payload
        request_id: Request ID from Lassare
        decision: 'approved' or 'rejected'
        reason: Required for 'rejected', optional for 'approved' (max 500 chars)
    """
    CALLBACK_SECRET = "your-callback-secret"

    # Build request
    body = {
        'requestId': request_id,
        'decision': decision,  # 'approved' or 'rejected'
        'decidedBy': 'ServiceNow Automation',
    }

    # Reason is REQUIRED for rejections, optional for approvals
    if decision == 'rejected':
        if not reason:
            raise ValueError("Reason is required for rejection decisions")
        body['reason'] = reason[:500]  # Max 500 characters
    elif reason:
        body['reason'] = reason

    # Sign request
    payload = json.dumps(body, separators=(',', ':'), sort_keys=True)
    timestamp = int(time.time())
    signed = f"{timestamp}.{payload}"
    signature = hmac.new(
        CALLBACK_SECRET.encode('utf-8'),
        signed.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()

    # Send to Lassare
    response = requests.post(
        callback_url,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'X-Lassare-Signature': f't={timestamp},v1={signature}'
        }
    )

    return response.json()
```

---

## Webhook Payload Format

When Lassare sends an approval request to your system:

```json
{
  "event": "request.created",
  "timestamp": "2025-12-11T10:30:00Z",
  "request": {
    "requestId": "req_abc123",
    "companyId": "comp_xyz",
    "title": "Deploy to Production",
    "description": "Requesting approval to deploy v2.1.0",
    "urgency": "high",
    "payload": {
      "service": "payment-api",
      "version": "v2.1.0"
    },
    "createdAt": "2025-12-11T10:30:00Z"
  },
  "notification": {
    "type": "initial",
    "expiresAt": "2025-12-11T12:30:00Z"
  },
  "webhookId": "hook_def456",
  "callback": {
    "url": "https://api.lassare.com/v1/webhooks/decisions/hook_def456",
    "method": "POST",
    "authentication": {
      "type": "hmac_sha256",
      "header": "X-Lassare-Signature",
      "format": "t={timestamp},v1={signature}"
    },
    "request": {
      "requestId": "req_abc123",
      "decision": "approved | rejected",
      "decidedBy": "system-name (optional)",
      "reason": "decision reason (optional)"
    }
  }
}
```

**Key Fields:**
- `request.requestId`: Unique ID for this approval request
- `request.payload`: Your custom data from the original pause request
- `callback.url`: Send your decision to this URL
- `callback.authentication`: How to sign your callback request

---

## Authentication Options

### Shared Secret (Simple)

Use the same secret for both directions:

```
Lassare → Your System: Verify with outbound secret
Your System → Lassare: Sign with same secret (callback secret)
```

**Best for**: Internal systems, simple integrations

### Separate Credentials (Enterprise)

Different authentication for each direction:

```
Lassare → Your System: Your API key/bearer token
Your System → Lassare: Lassare-generated callback secret
```

**Best for**: Enterprise systems, existing APIs with authentication

**Configure in webhook settings:**
- **Outbound Auth Type**: `API Key`, `Bearer Token`, or `None`
- **Outbound Auth Value**: Your API key (e.g., `sk_live_...`)
- **Callback Secret**: Auto-generated by Lassare

---

## Security

### Always Verify Signatures

**✅ DO:**
```python
# Verify BEFORE parsing JSON
if not verify_signature(raw_body, signature, secret):
    return 401

data = json.loads(raw_body)  # Safe now
```

**❌ DON'T:**
```python
data = request.json  # Parsed before verification - UNSAFE!
if not verify_signature(json.dumps(data), signature, secret):
    return 401
```

### Enable Timestamp Validation

Prevent replay attacks:

```python
# Reject old requests (older than 5 minutes)
timestamp = int(parts['t'])
if abs(time.time() - timestamp) > 300:
    return 401  # Too old or too far in future
```

Enable in webhook settings:
- ☑ **Require timestamp in callback signatures**
- **Tolerance**: `300` seconds (5 minutes)

### Use HTTPS Only

- Your webhook URL must use HTTPS
- Lassare's callback URL uses HTTPS (enforced)
- Store secrets in environment variables

---

## Examples

### ServiceNow Integration

```python
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

@app.post('/webhooks/lassare')
def lassare_webhook():
    # 1. Verify signature (code from above)
    if not verify_signature(...):
        return {'error': 'Invalid signature'}, 401

    # 2. Parse webhook
    data = request.json
    request_id = data['request']['requestId']
    title = data['request']['title']

    # 3. Create ServiceNow incident
    snow_ticket = requests.post(
        'https://your-instance.service-now.com/api/now/table/incident',
        headers={'Authorization': f'Bearer {SNOW_TOKEN}'},
        json={
            'short_description': title,
            'category': 'Lassare Approval',
            'urgency': '2'
        }
    ).json()

    # 4. Check auto-approval rules
    if should_auto_approve(snow_ticket):
        send_decision(
            callback_url=data['callback']['url'],
            request_id=request_id,
            decision='approved',
            reason='Matches auto-approval policy'
        )

    return {'ticket': snow_ticket['result']['number']}, 200
```

### OPA Policy Engine

```python
import requests

def check_approval_policy(data):
    """Check OPA policy to auto-approve."""
    policy_input = {
        'request': {
            'title': data['request']['title'],
            'urgency': data['request']['urgency'],
            'requester': data['request'].get('requestedBy'),
            'context': data['request']['payload']
        }
    }

    # Query OPA
    response = requests.post(
        'http://opa:8181/v1/data/lassare/allow_auto_approve',
        json={'input': policy_input}
    )

    result = response.json()

    if result['result']:
        return 'approved'
    else:
        return None  # Manual approval required
```

---

## Testing

### Test Webhook Delivery

1. Go to **Settings** → **Webhooks** → **Your Webhook**
2. Click **"Test Webhook"**
3. Lassare sends a test payload to your URL
4. Verify you can parse and validate the signature

### Test Sending Decision to Lassare

Send a test decision from your external system:

```bash
curl -X POST "https://api.lassare.com/v1/webhooks/decisions/hook_abc123" \
  -H "Content-Type: application/json" \
  -H "X-Lassare-Signature: t=$(date +%s),v1=YOUR_SIGNATURE" \
  -d '{
    "requestId": "req_test",
    "decision": "approved",
    "test": true
  }'
```

Response:
```json
{
  "success": true,
  "message": "Test mode: Signature valid, decision not recorded",
  "requestId": "req_test",
  "webhookId": "hook_abc123"
}
```

---

## Monitoring Webhook Health

The Lassare Portal provides two views to monitor your webhook's health:

### Delivery Log

View all webhook deliveries in **Settings** → **Webhooks** → **[Your Webhook]** → **Delivery Log**.

| Column | Description |
|--------|-------------|
| Time | When the delivery was attempted |
| Event | Event type (e.g., `request.created`, `request.decided`) |
| Status | `SUCCESS` or `FAILURE` |
| HTTP | Response status code from your endpoint |
| Latency | Response time in milliseconds |
| Request | Approval request ID (click to copy) |
| Project | Project ID (click to copy) |
| Source | `GATEWAY` (live) or `TEST` (test delivery) |
| Error | Error message if delivery failed |

### Availability History

Track why your webhook was available or unavailable in **Settings** → **Webhooks** → **[Your Webhook]** → **Availability History**.

| Event | Description |
|-------|-------------|
| `OPENED` | Circuit breaker tripped after 3 consecutive failures |
| `RESET` | Circuit breaker manually reset by user |
| `DISABLED` | Webhook manually disabled by user |
| `ENABLED` | Webhook manually enabled by user |

**Circuit Breaker Behavior:**
- Opens after 3 consecutive delivery failures
- When open, all deliveries are skipped (logged with `CIRCUIT_BREAKER_OPEN` error)
- Reset manually via **Settings** → **Webhooks** → **Reset Circuit Breaker**

---

## Troubleshooting

### Signature Verification Fails

**Problem**: `401 Invalid signature`

**Solutions:**
1. **Check secret**: Use outbound secret for incoming webhooks, callback secret for outbound decisions
2. **Raw body**: Verify signature on raw request body, NOT parsed JSON
3. **Clock sync**: Ensure system time is synced (NTP)

### Callback Returns 404

**Problem**: `404 Webhook not found`

**Solutions:**
1. **Correct webhook ID**: Use `webhookId` from webhook payload
2. **Check URL**: Verify callback URL format

### Callback Returns 403

**Problem**: `403 Forbidden`

**Solutions:**
1. **Configure approver**: Add webhook as system approver in project settings
2. **Check policy**: Verify webhook is assigned to an approval policy

### Callback Returns 409

**Problem**: `409 Conflict` with message `"Request {request_id} already {status}"`

**Cause**: The request is no longer pending. It may have been:
- **Cancelled** by an administrator
- **Approved/Rejected** by another approver (first-response-wins)
- **Expired** due to timeout

**Solutions:**
1. **Handle gracefully**: Treat 409 as acknowledgment that no action is needed
2. **Check status first** (optional): Query `GET /v1/requests/{requestId}` before sending decision
3. **Log for audit**: Record the 409 response for your audit trail

**Example Response:**
```json
{
  "error": "REQUEST_ALREADY_DECIDED",
  "message": "Request req_abc123 already cancelled"
}
```

**Note**: This is expected behavior in distributed systems. Your webhook should not retry on 409 - the request has been handled.

---

## Node.js Examples

### Receive Webhook

```javascript
const express = require('express');
const crypto = require('crypto');

const app = express();
const WEBHOOK_SECRET = process.env.LASSARE_WEBHOOK_SECRET;

app.post('/webhooks/lassare', express.text({type: '*/*'}), (req, res) => {
  const body = req.body;
  const signature = req.headers['x-lassare-signature'] || '';

  // Verify signature
  if (!verifySignature(body, signature, WEBHOOK_SECRET)) {
    return res.status(401).json({error: 'Invalid signature'});
  }

  const data = JSON.parse(body);

  // Process and send decision
  processApproval(data)
    .then(() => res.json({status: 'processed'}))
    .catch(err => res.status(500).json({error: err.message}));
});

function verifySignature(body, signatureHeader, secret) {
  const parts = Object.fromEntries(
    signatureHeader.split(',').map(p => p.split('='))
  );
  const timestamp = parseInt(parts.t || '0');
  const expectedSig = parts.v1 || '';

  const signed = `${timestamp}.${body}`;
  const computed = crypto
    .createHmac('sha256', secret)
    .update(signed)
    .digest('hex');

  return crypto.timingSafeEqual(
    Buffer.from(computed),
    Buffer.from(expectedSig)
  );
}
```

### Send Decision

```javascript
const axios = require('axios');
const crypto = require('crypto');

async function sendDecision(callbackUrl, requestId, decision) {
  const CALLBACK_SECRET = process.env.LASSARE_CALLBACK_SECRET;

  const body = {
    requestId,
    decision,
    decidedBy: 'Automation',
    reason: 'Auto-approved'
  };

  const payload = JSON.stringify(body, Object.keys(body).sort());
  const timestamp = Math.floor(Date.now() / 1000);
  const signed = `${timestamp}.${payload}`;
  const signature = crypto
    .createHmac('sha256', CALLBACK_SECRET)
    .update(signed)
    .digest('hex');

  return axios.post(callbackUrl, payload, {
    headers: {
      'Content-Type': 'application/json',
      'X-Lassare-Signature': `t=${timestamp},v1=${signature}`
    }
  });
}
```

---

## Policy Configuration Rules

When using webhook approvers, there are important policy configuration rules:

### Escalation is Required

**Policies with System Approvers MUST have escalation configured.**

Unlike Person approvers (email, Slack), webhook approvers communicate with external systems that can fail permanently (network outage, service unavailable). Escalation ensures a human is notified when the webhook can't receive the request.

**Example**: If your ServiceNow integration is down and Lassare can't deliver the approval request after 4 retry attempts, the escalation policy kicks in and notifies your fallback human approvers.

In the Portal, you'll see an error if you try to save a policy with a System Approver but no escalation target: *"System Approver policies require escalation. Add a Person approver as escalation target."*

### No Reminders for System Approvers

**Lassare does not send reminder notifications to webhook approvers.**

Reminders are designed for humans who might need a nudge. Automated systems either process requests immediately or don't - reminders are meaningless. Instead, if your webhook doesn't respond, Lassare will:

1. Retry delivery (see retry schedule below)
2. Trigger escalation if all retries fail
3. Wait for timeout, then escalate or expire

### Retry Schedule

When delivering to a webhook approver, Lassare uses this retry schedule:

| Attempt | Delay | Total Wait |
|---------|-------|------------|
| 1 | Immediate | 0s |
| 2 | 5 seconds | 5s |
| 3 | 15 seconds | 20s |
| 4 | 45 seconds | 65s |

**After 4 failed attempts**: Lassare triggers immediate escalation (if configured). This happens within ~1 minute of the initial request, giving your escalation approvers maximum time to respond before the request expires.

### Approver Type Restrictions

**Policies cannot mix Person and System approvers.**

A single policy can have:
- **Multiple Person approvers** (e.g., 3 email/Slack approvers - all notified, first response wins)
- **Exactly 1 System approver** (webhook-based approver)

You cannot add a System approver to a policy that already has Person approvers, or vice versa. This ensures consistent delivery behavior and timeout handling.

### Escalation Targets Must Be Person Approvers

**Escalation targets can only be Person approvers (email, Slack).**

When escalation triggers, it always goes to humans. You cannot configure a webhook as an escalation target - if your primary webhook fails, escalation to another webhook would likely fail too.

---

## FAQ

**Q: Can I use the same webhook for multiple projects?**
A: Yes! Company-level webhooks can be assigned as system approvers across multiple projects.

**Q: What happens if my webhook is down?**
A: Lassare retries 4 times with exponential backoff: immediately, then at 5s, 15s, and 45s. After 3 consecutive failures across multiple requests, the circuit breaker opens. You can reset it in the Portal.

**Q: Can I send decisions asynchronously?**
A: Yes! Your webhook can return 200 immediately, then send the decision later when ready. Just ensure you send within the request timeout (default: 2 hours).

**Q: How do I rotate secrets?**
A: In the Portal, go to **Settings** → **Webhooks** → **Your Webhook** → **Regenerate Secret**. The old secret remains valid for 24 hours.

**Q: Can I test without creating real approval requests?**
A: Yes! Use the test mode flag in callback requests: `{"test": true}`. This validates signatures without recording decisions.

---

## Next Steps

- [Decision Callbacks Guide](./webhooks.md) - Receive notifications when decisions are made
- [Email Notifications](./email-notifications.md) - Configure email approvers
- [Slack Notifications](./slack-notifications.md) - Configure Slack approvers
- [API Reference](../api/reference.md) - Full API documentation

**Need help?** Contact support@lassare.com
