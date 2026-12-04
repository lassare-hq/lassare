# Troubleshooting Guide

**Last Updated**: 2026-12-04
**Status**: Current

---

This guide helps you diagnose and resolve common issues with Lassare.

## Quick Diagnostics

### Check System Status
```bash
# Health check
curl https://api.lassare.com/health
```

Expected response:
```json
{
  "status": "healthy",
  "service": "lassare-gateway"
}
```

### Verify Authentication
```bash
# Test API key validity
curl -H "Authorization: Bearer YOUR_API_KEY" \
  https://api.lassare.com/v1/requests/test_request_id

# Expected: 401 if invalid key, 404 if valid but request not found
```

## Common Issues

### 1. Authentication Failures (401 Unauthorized)

#### Symptoms
- All API requests return 401 Unauthorized
- Error message: "Missing or invalid Authorization header"

#### Solutions

**A. Missing Bearer Prefix**
```python
# Wrong
headers = {"Authorization": "my-api-key"}

# Correct
headers = {"Authorization": "Bearer my-api-key"}
```

**B. Using SDK (Recommended)**
```python
# SDK handles auth automatically
from lassare import LassareClient

client = LassareClient(api_key="lsk_your_key")
```

**C. API Key Revoked or Expired**
- Check your API key status in the [Portal](https://portal.lassare.com) under **Settings** > **API Keys**
- Generate a new API key if needed

---

### 2. Request Not Found (404)

#### Symptoms
- `GET /v1/requests/{id}` returns 404
- Error: "Request not found or access denied"

#### Solutions

**A. Cross-Tenant Access**
- Requests are isolated by company
- You can only access requests from your own company
- Verify the request was created with your API key

**B. Request ID Typo**
- Double-check the request_id for typos
- Request IDs are case-sensitive
- Copy-paste from creation response instead of manual entry

---

### 3. Request Already Decided (409 Conflict)

#### Symptoms
- `POST /v1/decision` returns 409 Conflict
- Error: "REQUEST_ALREADY_DECIDED"

#### Solution

This is **expected behavior** — Lassare uses first-response-wins. When multiple approvers respond, only the first decision is accepted.

```python
# Handle gracefully in your code
try:
    client.submit_decision(request_id, "approve")
except ConflictError as e:
    # Another approver responded first
    print(f"Already decided by {e.decided_by}")
```

---

### 4. Callback Not Received

#### Symptoms
- Decision callback URL not receiving notifications
- Events occur but no HTTP POST to your `callbackUrl`

#### Solutions

**A. Endpoint Not HTTPS**
```
# Wrong: HTTP not allowed
callbackUrl: "http://agent.example.com/webhook"

# Correct: HTTPS required
callbackUrl: "https://agent.example.com/webhook"
```

**B. Endpoint Not Reachable**
- Verify your endpoint is publicly accessible from the internet
- Check firewall rules allow inbound HTTPS
- Test with: `curl -X POST https://your-server.com/callback -d '{"test": true}'`

**C. HMAC Signature Verification Failing**
```python
import hmac, hashlib, json

def verify_signature(payload: dict, signature: str, secret: str) -> bool:
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature or '', expected)
```

**D. Circuit Breaker Opened**
- After 5 consecutive failures, Lassare stops sending callbacks to your endpoint
- Fix your endpoint, then wait ~2 minutes for automatic recovery
- See [Webhook Approvers Guide](system-approvers.md) for circuit breaker details

---

### 5. Notifications Not Sent

#### Symptoms
- Request created successfully
- But approvers don't receive Slack messages or emails

#### Solutions

**A. Slack Not Connected**
- Verify your Slack workspace is connected in the [Portal](https://portal.lassare.com)
- Go to **Settings** > **Integrations** and check Slack status
- Re-authorize if needed

**B. Approver Not Verified**
- Email approvers must verify their email address
- Check the **Approvers** section in Portal for verification status
- Resend verification email if needed

**C. Wrong Approver Assigned to Policy**
- Verify the policy has the correct approvers assigned
- Go to **Projects** > **Policies** and review approver assignments

**D. Email in Spam**
- Check spam/junk folder for emails from `notifications@lassare.com`
- Add `notifications@lassare.com` to your email whitelist

---

### 6. Timeout/Escalation Not Working

#### Symptoms
- Request doesn't expire after the expected time
- Escalation not triggered

#### Solutions

**A. Check Urgency Level**
Check which urgency level your request uses:

| Urgency | Timeout | Escalation At |
|---------|---------|---------------|
| `critical` | 15 min | 7.5 min (50%) |
| `standard` | 2.5 hrs | 2 hrs (80%) |
| `extended` | 48 hrs | 38 hrs (80%) |

**B. Escalation Not Configured**
- Escalation requires secondary approvers in the policy
- Go to **Projects** > **Policies** > Edit your policy
- Add approvers to the **Escalation** section

**C. Using Default Urgency**
If you don't specify `urgency` in your request, the policy's default urgency is used. Check your policy configuration.

---

### 7. WebSocket Connection Issues

#### Symptoms
- SDK can't connect or keeps disconnecting
- `ConnectionError` or timeout when calling `pause_for_human()`

#### Solutions

**A. Network/Firewall**
- Ensure outbound WebSocket connections (`wss://`) are allowed
- Some corporate firewalls block WebSocket — check with your network admin

**B. API Key Invalid**
- WebSocket connections require a valid API key
- Check that your key is not expired or revoked

**C. Using Context Manager**
```python
# Correct: use context manager to manage connection
with client:
    response = client.pause_for_human(request)

# Or explicit connect/disconnect
client.connect()
try:
    response = client.pause_for_human(request)
finally:
    client.disconnect()
```

---

### 8. Rate Limit Exceeded (429)

#### Symptoms
- Requests fail with `RATE_LIMIT_EXCEEDED`

#### Solutions
- Wait the number of seconds given in the error message, then retry
- Spread requests out or add exponential backoff
- See the [Rate Limits Guide](./rate-limits.md) for detailed information

---

### 9. PII Not Redacted

#### Symptoms
- Sensitive data visible in request details

#### Solution

Always specify PII fields when creating requests:

```python
client.pause_for_human(PauseRequest(
    project_id="proj_abc",
    payload={
        "customer_email": "john@example.com",
        "amount": 5000
    },
    pii_fields=["customer_email"],  # Mark sensitive fields
    title="Approve refund"
))
```

See [Authentication & Security](./security.md) for more on data protection.

---

## Debugging with SDKs

### Enable Debug Logging

**Python**
```python
import logging

logging.basicConfig(level=logging.DEBUG)
logging.getLogger('lassare').setLevel(logging.DEBUG)
```

**JavaScript**
```javascript
const client = new LassareClient({
    apiKey: 'YOUR_API_KEY',
    debug: true
});
```

---

## Getting Help

### Before Contacting Support

1. Check this troubleshooting guide
2. Verify your API key and authentication
3. Test with a minimal reproduction case
4. Collect relevant request IDs and timestamps

### Contact Support

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub**: [github.com/lassare-hq/feedback/issues](https://github.com/lassare-hq/feedback/issues)

### Information to Include

When reporting issues, provide:
- Request IDs
- Timestamps (with timezone)
- Error messages (full text)
- SDK version and language
- Minimal code to reproduce
