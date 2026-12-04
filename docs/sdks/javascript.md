# JavaScript SDK

**Last Updated**: 2026-03-24
**Status**: Current

---

**Official JavaScript/TypeScript client library for Lassare Gateway**

**The SDK is designed to BLOCK agent execution until a human decision is made.**
This is the core purpose of Lassare - forcing agents to stop and wait for approval.

---

## Installation

```bash
npm install @lassare/sdk
```

**Requirements**: Node.js 18+ or Browser (ES2022+)

**For Node.js** (WebSocket support):
```bash
npm install ws
```

> **Note**: The SDK uses WebSocket for instant decision delivery (< 100ms latency). Browsers have native WebSocket support; Node.js requires the `ws` package.

---

## Quick Start

```typescript
import { LassareClient, RequestStatus } from '@lassare/sdk';

// Initialize client with API key
const client = new LassareClient({
  apiKey: 'lsk_your_api_key'  // API key from Portal
});

// Connect to WebSocket
await client.connect();

// This call BLOCKS until a human approves, rejects, or the request expires
const decision = await client.pauseForHuman({
  projectId: 'proj_abc123',
  policyId: 'pol_xyz789',
  payload: { amount: 50000, destination: 'new_account' },
  title: 'Approve large transaction',
  description: 'User requested withdrawal of $50,000 to new account',
});

// Code only reaches here AFTER human decision
if (decision.status === RequestStatus.APPROVED) {
  console.log(`Approved by ${decision.decidedBy}`);
  await executeTransaction();
} else if (decision.status === RequestStatus.REJECTED) {
  console.log(`Rejected: ${decision.comment}`);
  await cancelTransaction();
} else { // EXPIRED
  console.log('Request expired without decision');
  await handleTimeout();
}

// Disconnect when done
await client.disconnect();
```

---

## Client Initialization

### LassareClient

```typescript
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({
  apiKey: 'lsk_your_api_key',  // Required: API key from Portal
  wsUrl: 'wss://ws.lassare.com'  // Optional: WebSocket URL (default: production)
});
```

**Options**:
- `apiKey` (string, required): API key from the Lassare Portal
- `wsUrl` (string, optional): WebSocket URL (default: `wss://ws.lassare.com`)
- `heartbeatInterval` (number, optional): Heartbeat interval in ms (default: 30000)

---

## Methods

### pauseForHuman()

**BLOCKS** agent execution until a human decision is made. This is the primary method for requesting human approval.

```typescript
import { Urgency, DecisionTimeoutError } from '@lassare/sdk';

// This call BLOCKS until decision is made
const decision = await client.pauseForHuman({
  projectId: 'proj_abc123',
  policyId: 'pol_xyz789',
  payload: { version: '2.0.0', env: 'prod' },
  title: 'Deploy to production',
  description: 'Deploy version 2.0.0',
  // urgency uses policy default; override with urgency: Urgency.CRITICAL if needed
}, 300000);  // Optional: max 5 minutes, then throw DecisionTimeoutError

// Code only reaches here AFTER human decision
if (decision.status === RequestStatus.APPROVED) {
  await executeDeployment();
}
```

**Parameters**:
- `request` (PauseRequest, required): The approval request details
- `timeoutMs` (number, optional): Max ms to wait (default: undefined = wait until expiry)

**PauseRequest Fields**:
- `projectId` (string, required): Project identifier from Portal
- `policyId` (string, optional): Policy ID from Portal's Approver Directory
- `payload` (object, required): Decision context data (max 100KB)
- `title` (string, optional): Brief title (max 100 chars)
- `description` (string, optional): Detailed description (max 500 chars)
- `urgency` (Urgency, optional): CRITICAL, STANDARD (default), or EXTENDED
- `metadata` (object, optional): Display metadata (max 5 key-value pairs)
- `piiFields` (string[], optional): Field names in payload to redact as PII
- `callbackUrl` (string, optional): Agent webhook URL for notifications
- `callbackSecret` (string, optional): HMAC secret for callback verification
- `callbackEvents` (string[], optional): Events to receive: `['decided', 'expired']`

**Returns (DecisionResponse)** - the final decision:
```typescript
{
  requestId: 'req_abc123',
  status: 'approved',  // 'approved' | 'rejected' | 'expired' | 'cancelled' | 'failed'
  createdAt: '2025-10-28T10:00:00Z',
  expiresAt: '2025-10-28T12:30:00Z',
  decidedBy: 'user@example.com',
  decidedAt: '2025-10-28T10:05:00Z',
  comment: 'Approved for deployment'
}
```

**Throws**:
- `DecisionTimeoutError`: If timeout is reached before decision
- `LassareError`: If API request fails

---

### createApprovalRequest()

Creates a decision request **WITHOUT blocking** (advanced use case).

Use this when you need to create a request and return immediately. Check status later with `getRequestStatus()` or use webhooks for notification.

```typescript
// Creates request but does NOT block (returns immediately)
const response = await client.createApprovalRequest({
  projectId: 'proj_abc123',
  policyId: 'pol_xyz789',
  payload: { amount: 50000 },
  title: 'Approve transaction',
});

// Response has status='pending' and requestId
console.log(`Created request: ${response.requestId}`);

// Do other SAFE work (logging, cleanup, etc.)
logPendingApproval(response.requestId);

// Later, check status when ready to proceed
const status = await client.getRequestStatus(response.requestId);
if (status.status === 'approved') {
  await executeTransaction();
} else if (status.status === 'pending') {
  // Still waiting for decision
}
```

**Parameters**:
- `request` (PauseRequest, required): The approval request details
- `timeoutMs` (number, optional): Max ms to wait for creation ack (default: 30000)

**Returns (DecisionResponse)**:
- `requestId`: The request identifier
- `status`: Initial status ('pending')
- `expiresAt`: When the request will expire

**Note**: For blocking behavior (wait until decision), use `pauseForHuman()` instead.

---

### cancelRequest()

Cancel a pending request.

```typescript
const cancelled = await client.cancelRequest('req_abc123');
if (cancelled) {
  console.log('Request cancelled');
}
```

**Parameters**:
- `requestId` (string, required): Request ID to cancel

**Returns**: `boolean` - true if cancelled successfully

---

### getRequestStatus()

Retrieve the current status of a decision request.

```typescript
const status = await client.getRequestStatus('req_abc123');
```

**Parameters**:
- `requestId` (string, required): Request ID from pauseForHuman()

**Returns (DecisionResponse)**:
```typescript
{
  requestId: 'req_abc123',
  status: 'approved',  // 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled' | 'failed'
  createdAt: '2025-10-28T10:00:00Z',
  expiresAt: '2025-10-28T12:30:00Z',
  assignees: ['user@example.com'],  // Who was notified
  decision: 'approved',
  decidedBy: 'user@example.com',
  decidedAt: '2025-10-28T10:05:00Z',
  comment: 'Approved for deployment'
}
```

---

## Error Handling

The SDK throws `LassareError` (alias for `WebSocketError`) for failures:

```typescript
import { LassareClient, LassareError, AuthenticationError, ConnectionError } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

try {
  await client.connect();
  const response = await client.pauseForHuman({
    projectId: 'proj_abc123',
    policyId: 'pol_xyz789',
    payload: { action: 'deploy' },
    title: 'Deploy to production'
  });
} catch (error) {
  if (error instanceof AuthenticationError) {
    console.error('Invalid API key');
  } else if (error instanceof ConnectionError) {
    console.error('WebSocket connection failed');
  } else if (error instanceof LassareError) {
    console.error('Error:', error.message);
    console.error('Error code:', error.errorCode);
  } else {
    console.error('Unexpected error:', error);
  }
}
```

**Error Types**:
- `AuthenticationError`: Invalid API key
- `ConnectionError`: WebSocket connection failed or lost
- `DecisionTimeoutError`: Timeout reached before decision
- `WebSocketError` / `LassareError`: General errors

**Error Properties**:
- `message` (string): Human-readable error message
- `errorCode` (string): Machine-readable error code

---

## Blocking Behavior

The SDK **blocks by default** using WebSocket for instant decision delivery (< 100ms latency).

### With Timeout

```typescript
import { DecisionTimeoutError } from '@lassare/sdk';

try {
  // Block for max 5 minutes (300000 ms)
  const decision = await client.pauseForHuman(request, 300000);
} catch (error) {
  if (error instanceof DecisionTimeoutError) {
    console.log(`No decision after ${error.timeoutMs}ms`);
    // Handle timeout (request may still be pending)
  }
}
```

### Without Timeout (Wait Until Expiry)

```typescript
// Block until decision or request expiry (based on urgency level)
const decision = await client.pauseForHuman(request);
// Will wait up to: 15min (CRITICAL), 2.5hr (STANDARD), or 48hr (EXTENDED)
```

---

## Using Webhooks

For real-time notifications, set up a webhook endpoint:

```typescript
import express from 'express';
import crypto from 'crypto';

const app = express();
app.use(express.json());

// Register webhook in PauseRequest
const response = await client.pauseForHuman({
  // ...
  callbackUrl: 'https://agent.example.com/webhook',
  callbackSecret: 'secret_abc123',
  callbackEvents: ['decided', 'expired']
});

// Your agent's webhook endpoint
app.post('/webhook', (req, res) => {
  const signature = req.headers['x-lassare-signature'] as string;
  const payload = req.body;

  // Verify HMAC signature
  if (!verifySignature(payload, signature, 'secret_abc123')) {
    return res.status(401).json({ error: 'Invalid signature' });
  }

  // Handle decision
  if (payload.event === 'decided') {
    if (payload.decision === 'approved') {
      console.log('✅ Approved! Resuming execution...');
      // Resume your agent
    } else {
      console.log('❌ Rejected. Aborting...');
    }
  } else if (payload.event === 'expired') {
    console.log('⏰ Expired! Handling timeout...');
  }

  res.json({ status: 'ok' });
});

function verifySignature(payload: any, signature: string, secret: string): boolean {
  const payloadJson = JSON.stringify(payload, null, 0);
  const expected = 'sha256=' + crypto
    .createHmac('sha256', secret)
    .update(payloadJson)
    .digest('hex');

  return crypto.timingSafeEqual(
    Buffer.from(signature),
    Buffer.from(expected)
  );
}

app.listen(3000);
```

---

## Examples

### Example 1: Production Deployment (TypeScript)

```typescript
import { LassareClient, Urgency, RequestStatus } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

async function deployToProduction(version: string): Promise<void> {
  console.log(`Starting deployment of version ${version}...`);

  await client.connect();

  try {
    // This call BLOCKS until human decision is made
    const decision = await client.pauseForHuman({
      projectId: 'proj_api',
      policyId: 'pol_production_deploys',
      payload: {
        version,
        environment: 'production',
        changes: ['Feature A', 'Bug fix B']
      },
      title: `Deploy version ${version} to production`,
      description: `Deploy API v${version} to production environment`,
      urgency: Urgency.CRITICAL  // Override policy default for production deploys
    });

    // Code only reaches here AFTER human decision
    if (decision.status === RequestStatus.APPROVED) {
      console.log(`Approved by ${decision.decidedBy}!`);
      await executeDeployment(version);
    } else if (decision.status === RequestStatus.REJECTED) {
      console.log(`Rejected: ${decision.comment || 'N/A'}`);
      throw new Error('Deployment rejected');
    } else { // EXPIRED
      console.log('Approval timeout!');
      throw new Error('Deployment approval timeout');
    }
  } finally {
    await client.disconnect();
  }
}

async function executeDeployment(version: string): Promise<void> {
  console.log(`Executing deployment of ${version}...`);
  // Your deployment logic here
}
```

---

### Example 2: Data Deletion with Webhooks

```typescript
import { LassareClient, Urgency } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

async function deleteUserData(userId: string): Promise<void> {
  await client.connect();

  // Request approval for data deletion
  // Uses callbackUrl for webhook notification when decision is made
  const response = await client.pauseForHuman({
    projectId: 'proj_gdpr',
    policyId: 'pol_data_deletion',
    payload: {
      userId,
      action: 'delete',
      scope: 'all_data'
    },
    title: `Delete user data for ${userId}`,
    description: 'Irreversible GDPR data deletion request',
    // urgency uses policy default; override if needed
    callbackUrl: 'https://agent.example.com/webhook',
    callbackSecret: 'secret_xyz',
    callbackEvents: ['decided']
  });

  console.log(`Deletion request: ${response.requestId}`);
  console.log(`Status: ${response.status}`);

  await client.disconnect();
}
```

---

## Environment Variables

Set API key via environment variable:

```bash
export LASSARE_API_KEY="lsk_your_api_key"
# WebSocket URL defaults to wss://ws.lassare.com - no need to set
```

```typescript
const client = new LassareClient({
  apiKey: process.env.LASSARE_API_KEY!,
  wsUrl: process.env.LASSARE_WS_URL || 'wss://ws.lassare.com'
});
```

---

## TypeScript Support

The SDK is written in TypeScript and includes full type definitions:

```typescript
import type {
  PauseRequest,
  DecisionResponse,
  Urgency
} from '@lassare/sdk';

const request: PauseRequest = {
  projectId: 'proj_123',
  policyId: 'pol_456',
  payload: { action: 'deploy' },
  title: 'Deploy',
  // urgency uses policy default; override with urgency: Urgency.CRITICAL if needed
};

const response: DecisionResponse = await client.pauseForHuman(request);
```

---

## API Reference

For complete API documentation, see:
- [API Reference](../api/reference.md)
- [Interactive Swagger UI](https://api.lassare.com/docs)

---

## Source Code

**GitHub**: [github.com/lassare-hq/lassare-js](https://github.com/lassare-hq/lassare-js)

**License**: MIT

---

## Support

Need help with the JavaScript SDK?

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub Issues**: [github.com/lassare-hq/lassare-js/issues](https://github.com/lassare-hq/lassare-js/issues)
- **Documentation**: [docs.lassare.com](https://docs.lassare.com)
