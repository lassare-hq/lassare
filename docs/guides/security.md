# Authentication & Security

**Last Updated**: 2026-03-24
**Status**: Current

---

## Authentication

All SDK interactions with Lassare are authenticated using **API keys**.

### API Keys

API keys are generated in the [Lassare Portal](https://portal.lassare.com):

1. Navigate to **Settings** > **API Keys**
2. Click **Generate API Key**
3. Copy the key (format: `lsk_...`)

```python
# Python SDK
from lassare import LassareClient

client = LassareClient(api_key="lsk_your_api_key")
```

```typescript
// JavaScript SDK
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });
```

### Key Security

- **Keep keys secret**: Never commit API keys to version control
- **Use environment variables**: Store keys in `LASSARE_API_KEY` environment variable
- **Rotate regularly**: Generate new keys and revoke old ones periodically
- **Scope to projects**: Each key is tied to a specific project

---

## WebSocket Security

The Lassare SDKs use authenticated WebSocket connections for real-time decision delivery.

- **TLS encryption**: All connections use `wss://` (WebSocket Secure)
- **Token authentication**: API key is sent as a custom header during the WebSocket handshake

---

## Decision Callback Security

When using [decision callbacks](./webhooks.md), Lassare signs every HTTP callback with HMAC-SHA256 so you can verify the request came from Lassare.

### HMAC Signature Verification

Every callback includes an `X-Lassare-Signature` header containing the HMAC-SHA256 digest of the request body.

**Python**:
```python
import hmac
import hashlib
import json

def verify_callback(payload: dict, signature: str, secret: str) -> bool:
    payload_json = json.dumps(payload, separators=(',', ':'))
    expected = hmac.new(
        secret.encode('utf-8'),
        payload_json.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature, expected)
```

**Node.js**:
```javascript
const crypto = require('crypto');

function verifyCallback(payload, signature, secret) {
  const payloadJson = JSON.stringify(payload);
  const expected = crypto
    .createHmac('sha256', secret)
    .update(payloadJson)
    .digest('hex');
  return crypto.timingSafeEqual(
    Buffer.from(signature),
    Buffer.from(expected)
  );
}
```

**Always verify signatures** before processing callback data. Reject any request with an invalid or missing signature.

---

## Email Approval Security

Email approval links are protected with multiple layers:

- **Time-limited**: Links expire with the request (based on urgency level)
- **Single-use**: Each link can only be used once
- **HMAC-signed**: Link tokens are cryptographically signed for integrity
- **Email-bound**: Tokens are tied to the specific approver's email address

---

## Data Protection

### PII Redaction

Lassare supports automatic PII redaction in logs. Specify sensitive fields when creating a request:

```python
response = client.pause_for_human(
    PauseRequest(
        project_id="proj_456",
        payload={
            "customer_email": "user@example.com",
            "ssn": "123-45-6789",
            "action": "refund"
        },
        pii_fields=["customer_email", "ssn"],
        title="Approve refund"
    )
)
```

PII fields are:
- Redacted in application logs
- Stored encrypted at rest in DynamoDB
- Visible only to authorized approvers in the notification

### Encryption

- **In transit**: All API and WebSocket connections use TLS 1.2+
- **At rest**: DynamoDB data is encrypted using AWS-managed keys (AES-256)
- **Secrets**: Sensitive configuration (Slack tokens, webhook secrets) stored in AWS Secrets Manager

---

## Best Practices

1. **Use SDKs over REST API**: SDKs handle authentication and error handling automatically
2. **Verify callbacks**: Always validate HMAC signatures on decision callbacks
3. **Rotate API keys**: Generate new keys periodically and revoke compromised ones
4. **Use environment variables**: Never hardcode API keys in source code
5. **Mark PII fields**: Use `piiFields` for any sensitive data in request payloads
6. **Monitor audit logs**: Review the activity log in Portal for unusual patterns

---

## Next Steps

- [API Reference](../api/reference.md) - Full API documentation
- [Decision Callbacks](./webhooks.md) - Callback setup and HMAC verification
- [Troubleshooting](./troubleshooting.md) - Common issues and solutions
