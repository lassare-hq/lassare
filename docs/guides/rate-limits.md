# Rate Limits

**Last Updated**: 2026-12-04
**Status**: Current

---

## Overview

Lassare limits how many requests a company can create per minute. The limit protects the
service and connected tools such as Slack from bursts of traffic. It applies per company,
across all projects and API keys.

| Operation | Limit |
|-----------|-------|
| `pause_for_human()`, `ask`, `approve` | 100 requests/minute per company |

The limit uses a token bucket: tokens refill continuously, so short bursts are fine as long
as the average stays under the limit.

Self-hosted deployments can change the limit with the `RATE_LIMIT_PER_MINUTE` environment
variable on the WebSocket Lambda function.

---

## Rate Limit Exceeded

When the limit is reached, the request is rejected with the error code `RATE_LIMIT_EXCEEDED`.
The message says how many seconds to wait:

```json
{
  "type": "error",
  "payload": {
    "code": "RATE_LIMIT_EXCEEDED",
    "message": "Rate limit exceeded (100/min). Retry after 2 seconds."
  }
}
```

---

## Handling Rate Limits

Both SDKs raise a `WebSocketError` that carries the error code.

### Python SDK

```python
import time

from lassare import LassareClient, PauseRequest, WebSocketError

client = LassareClient(api_key="lsk_your_key")

try:
    with client:
        response = client.pause_for_human(PauseRequest(
            project_id="proj_abc",
            payload={"action": "deploy"},
            title="Deploy approval"
        ))
except WebSocketError as e:
    if e.error_code == "RATE_LIMIT_EXCEEDED":
        time.sleep(5)  # then retry
    else:
        raise
```

### JavaScript SDK

```typescript
import { LassareClient, WebSocketError } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_key' });

try {
  await client.connect();
  const response = await client.pauseForHuman({
    projectId: 'proj_abc',
    payload: { action: 'deploy' },
    title: 'Deploy approval',
  });
} catch (error) {
  if (error instanceof WebSocketError && error.errorCode === 'RATE_LIMIT_EXCEEDED') {
    // wait, then retry
  }
}
```

### Best Practices

1. **Back off**: When a request is rate limited, wait before retrying and increase the wait on each attempt
2. **Batch wisely**: Each `pause_for_human()` call counts as one request

---

## Next Steps

- [API Reference](../api/reference.md) - Full endpoint documentation
- [Troubleshooting](./troubleshooting.md) - Common issues
