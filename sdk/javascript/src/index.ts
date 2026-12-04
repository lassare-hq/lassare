/**
 * Lassare TypeScript/JavaScript SDK
 *
 * A TypeScript/JavaScript client library for the Lassare Gateway.
 * Enables AI agents to pause execution and request human decisions via Slack/Email.
 *
 * The SDK is designed to BLOCK agent execution until a human decision is made.
 * This is the core purpose of Lassare - forcing agents to stop and wait for approval.
 *
 * Version 0.3.0: WebSocket is now the default transport (Phase 23 migration complete).
 * The SDK uses WebSocket for instant decision delivery.
 *
 * Alternative delivery: Agents can also provide callbackUrl in requests to receive
 * decisions via HTTP POST webhook (works independently of WebSocket).
 *
 * @example
 * ```typescript
 * import { LassareClient, RequestStatus } from '@lassare/sdk';
 *
 * const client = new LassareClient({
 *   wsUrl: 'wss://ws.lassare.com',
 *   apiKey: 'lsk_prod_xxx...',
 * });
 *
 * await client.connect();
 *
 * // This call BLOCKS until a human approves, rejects, or it expires
 * const decision = await client.pauseForHuman({
 *   projectId: 'proj_abc123',
 *   policyId: 'pol_xyz789',
 *   payload: { amount: 50000, destination: 'new_account' },
 *   title: 'Approve large transaction',
 * });
 *
 * // Code only reaches here AFTER human decision
 * if (decision.status === RequestStatus.APPROVED) {
 *   executeTransaction();
 * } else if (decision.status === RequestStatus.REJECTED) {
 *   logRejection(decision.comment);
 * } else { // EXPIRED
 *   handleTimeout();
 * }
 *
 * await client.disconnect();
 * ```
 *
 * @packageDocumentation
 */

// WebSocket client - now the primary client (Phase 23 complete)
export {
  LassareWebSocketClient,
  WebSocketClient,
  WebSocketError,
  AuthenticationError,
  ConnectionError,
  DecisionTimeoutError,
  type WebSocketClientOptions,
} from './websocket-client';

// LassareClient is now an alias to LassareWebSocketClient
export { LassareWebSocketClient as LassareClient } from './websocket-client';
export { WebSocketError as LassareError } from './websocket-client';

// Shared types
export {
  Urgency,
  RequestStatus,
  type PauseRequest,
  type DecisionResponse,
  type ErrorResponse,
  type ClientOptions,
  type PauseOptions,
} from './types';

export const VERSION = '0.3.0'; // WebSocket-only release (REST polling removed)
