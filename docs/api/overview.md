# API Overview

**Last Updated**: 2026-03-24
**Status**: Current

---

**Lassare Gateway API**

The recommended way to integrate with Lassare is via our **official SDKs**. The SDKs handle connection management, real-time updates via WebSocket, and provide a simple blocking API.

---

## Quick Start with SDKs

### Python SDK

```bash
pip install lassare
```

```python
from lassare import LassareClient, PauseRequest, RequestStatus

client = LassareClient(api_key="lsk_your_api_key")

with client:
    decision = client.pause_for_human(PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_production_deploys",
        payload={"version": "2.0.0", "env": "production"},
        title="Deploy to production",
    ))

    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {decision.decided_by}!")
    else:
        print(f"Rejected: {decision.comment}")
```

**Full Documentation**: [Python SDK Guide](../sdks/python.md)

### JavaScript SDK

```bash
npm install @lassare/sdk
```

```typescript
import { LassareClient, RequestStatus } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

await client.connect();

try {
    const decision = await client.pauseForHuman({
        projectId: 'proj_abc123',
        policyId: 'pol_production_deploys',
        payload: { version: '2.0.0', env: 'production' },
        title: 'Deploy to production',
    });

    if (decision.status === RequestStatus.APPROVED) {
        console.log(`Approved by ${decision.decidedBy}!`);
    } else {
        console.log(`Rejected: ${decision.comment}`);
    }
} finally {
    await client.disconnect();
}
```

**Full Documentation**: [JavaScript SDK Guide](../sdks/javascript.md)

---

## Getting Your API Key

Obtain your API key from the Lassare Portal under **Settings** > **API Keys**.

API keys use the format `lsk_` followed by random characters (e.g., `lsk_abc123...`).

---

## How It Works

1. **Your agent calls `pause_for_human()`** - The SDK opens a WebSocket connection and sends the request
2. **Approvers are notified** - Based on your policy configuration (Slack, Email, or Webhook)
3. **Human makes decision** - Approve or reject via Slack, Email link, or Portal
4. **SDK returns the decision** - Your code continues with the result

The SDK handles all the complexity of:
- WebSocket connection management
- Real-time decision delivery (no polling)
- Timeout handling

---

## Urgency Levels

| Urgency | Reminder | Escalation | Timeout | Use Case |
|---------|----------|------------|---------|----------|
| `critical` | None | 7.5 min (50%) | 15 min | Time-sensitive (trading, incidents) |
| `standard` | 75 min (50%) | 2 hrs (80%) | 2.5 hours | Normal approvals (default) |
| `extended` | 24 hrs (50%) | 38 hrs (80%) | 48 hours | Strategic decisions |

---

## Rate Limits

| Operation | Rate Limit |
|-----------|------------|
| `pause_for_human()` | 100 requests/minute per company |
| Decision submissions | 50 requests/minute per user |

**Rate Limit Exceeded**:
The SDK raises a rate limit error. Implement exponential backoff in your retry logic.

---

## Error Handling

### Error Response Format

All errors return a consistent structure:

```json
{
  "error": "ERROR_CODE",
  "message": "Human-readable error message",
  "details": {
    "field": "Additional context"
  }
}
```

### Common Errors

| Error | Description |
|-------|-------------|
| `VALIDATION_ERROR` (400) | Invalid request parameters |
| `UNAUTHORIZED` (401) | Invalid or missing API key |
| `FORBIDDEN` (403) | Insufficient permissions |
| `NOT_FOUND` (404) | Resource not found |
| `REQUEST_ALREADY_DECIDED` (409) | Decision already made |
| `RATE_LIMIT_EXCEEDED` (429) | Rate limit exceeded |
| `INTERNAL_ERROR` (500) | Server error |

---

## Decision Callbacks (Optional)

For async workflows, you can receive notifications when decisions are made by including `callback_url` in your request:

```python
decision = client.pause_for_human(PauseRequest(
    project_id="proj_abc123",
    policy_id="pol_production_deploys",
    payload={"version": "2.0.0"},
    title="Deploy to production",
    callback_url="https://your-system.com/lassare-callback",
    callback_secret="your-hmac-secret",
))
```

> **Note**: For most agents, SDK blocking (`pause_for_human()`) is all you need. Callbacks are useful for notifying external logging/audit systems or for serverless architectures that can't maintain persistent connections.

**Documentation**: [Decision Callbacks Guide](../guides/webhooks.md)

---

## Next Steps

- [Getting Started](../getting-started/quickstart.md) - Get started in minutes
- [Full API Reference](reference.md) - Complete SDK and API documentation
- [Troubleshooting](../guides/troubleshooting.md) - Common issues

---

## Support

Need help with the API?

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub Issues**: [github.com/lassare-hq/docs/issues](https://github.com/lassare-hq/docs/issues)
