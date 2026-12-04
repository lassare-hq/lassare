/**
 * Lassare WebSocket Client
 *
 * WebSocket-based client for real-time decision delivery.
 * Eliminates polling overhead and provides instant notifications.
 *
 * WebSocket Migration
 * - Same public API as LassareClient
 * - Uses WebSocket instead of HTTP polling
 * - Heartbeat keep-alive (Node.js ws library)
 */

import type {
  PauseRequest,
  DecisionResponse,
} from './types';
import { RequestStatus } from './types';

/**
 * WebSocket-specific error class.
 */
export class WebSocketError extends Error {
  public readonly errorCode?: string;

  constructor(message: string, errorCode?: string) {
    super(message);
    this.name = 'WebSocketError';
    this.errorCode = errorCode;
  }
}

/**
 * Authentication error (invalid API key).
 */
export class AuthenticationError extends WebSocketError {
  constructor(message: string) {
    super(message, 'AUTHENTICATION_FAILED');
    this.name = 'AuthenticationError';
  }
}

/**
 * Connection error (connection failed or lost).
 */
export class ConnectionError extends WebSocketError {
  constructor(message: string) {
    super(message, 'CONNECTION_FAILED');
    this.name = 'ConnectionError';
  }
}

/**
 * Decision timeout error.
 */
export class DecisionTimeoutError extends WebSocketError {
  public readonly requestId: string;
  public readonly timeoutMs: number;

  constructor(requestId: string, timeoutMs: number) {
    super(
      `Timed out waiting for decision on request ${requestId} after ${timeoutMs}ms`,
      'DECISION_TIMEOUT'
    );
    this.name = 'DecisionTimeoutError';
    this.requestId = requestId;
    this.timeoutMs = timeoutMs;
  }
}

/**
 * Options for WebSocket client.
 */
export interface WebSocketClientOptions {
  /** WebSocket URL (default: wss://ws.lassare.com) */
  wsUrl?: string;
  /** Lassare API key (lsk_xxx format) */
  apiKey: string;
  /** Heartbeat interval in ms (default: 30000) */
  heartbeatInterval?: number;
}

interface PendingRequest {
  resolve: (value: any) => void;
  reject: (error: Error) => void;
}

/**
 * WebSocket message types.
 */
interface WebSocketMessage {
  type: 'pause_for_human' | 'ask' | 'get_status' | 'cancel' | 'created' | 'resolved' | 'status' | 'cancelled' | 'error';
  id: string | null;
  payload: Record<string, any>;
}

/**
 * WebSocket client for Lassare Gateway.
 *
 * Provides the same API as LassareClient but uses WebSocket for
 * instant decision delivery instead of HTTP polling.
 *
 * @example
 * ```typescript
 * import { LassareWebSocketClient } from 'lassare';
 *
 * const client = new LassareWebSocketClient({
 *   wsUrl: 'wss://ws.lassare.com',
 *   apiKey: 'lsk_prod_xxx...'
 * });
 *
 * // Connect and make requests
 * await client.connect();
 *
 * const decision = await client.pauseForHuman({
 *   projectId: 'proj_abc',
 *   policyId: 'pol_xyz',
 *   payload: { action: 'deploy' },
 *   title: 'Approve deployment'
 * });
 *
 * console.log('Decision:', decision.status);
 *
 * await client.disconnect();
 * ```
 */
export class LassareWebSocketClient {
  private wsUrl: string;
  private apiKey: string;
  private heartbeatInterval: number;

  private ws: WebSocket | null = null;
  private connected = false;
  private pendingRequests = new Map<string, PendingRequest>();
  private requestIdToMessageId = new Map<string, string>(); // server request_id → client message_id
  private resolveOnCreated = new Set<string>(); // Message IDs that resolve on 'created' instead of 'resolved'
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null;

  constructor(options: WebSocketClientOptions) {
    if (!options.apiKey) {
      throw new Error('apiKey is required for authentication');
    }

    this.wsUrl = (options.wsUrl || 'wss://ws.lassare.com').replace(/\/$/, '');
    this.apiKey = options.apiKey;
    this.heartbeatInterval = options.heartbeatInterval || 30000;
  }

  /**
   * Establish WebSocket connection.
   */
  async connect(): Promise<void> {
    if (this.connected) {
      return;
    }

    return new Promise((resolve, reject) => {
      try {
        // Use ws library in Node.js (supports custom headers), or native WebSocket in browser.
        // Node 22+ has native WebSocket but it doesn't support custom headers,
        // so we prefer ws when available (i.e. in Node.js).
        let ws: WebSocket = undefined as unknown as WebSocket;
        let useWsLib = false;
        if (typeof process !== 'undefined' && process.versions?.node) {
          try {
            // eslint-disable-next-line @typescript-eslint/no-var-requires
            const { WebSocket: WS } = require('ws');
            ws = new WS(this.wsUrl, {
              headers: { 'Authorization': `Bearer ${this.apiKey}` },
            });
            useWsLib = true;
          } catch {
            // ws not installed, fall through to native WebSocket
          }
        }
        if (!useWsLib) {
          // Browser (or Node without ws): use Sec-WebSocket-Protocol to carry the API key
          ws = new WebSocket(this.wsUrl, `Bearer.${this.apiKey}`);
        }
        this.ws = ws;

        ws.onopen = () => {
          this.connected = true;
          this.startHeartbeat();
          resolve();
        };

        ws.onerror = (event) => {
          reject(new ConnectionError(`WebSocket connection failed: ${event}`));
        };

        ws.onclose = (event) => {
          this.handleDisconnect();
          if (event.code === 4001 || event.code === 1008) {
            reject(new AuthenticationError('Authentication failed'));
          }
        };

        ws.onmessage = (event) => {
          this.handleMessage(JSON.parse(event.data as string));
        };

      } catch (error) {
        reject(new ConnectionError(`Failed to create WebSocket: ${error}`));
      }
    });
  }

  /**
   * Close WebSocket connection.
   */
  async disconnect(): Promise<void> {
    this.stopHeartbeat();
    this.connected = false;

    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }

    // Reject all pending requests
    for (const [, pending] of this.pendingRequests) {
      pending.reject(new ConnectionError('WebSocket disconnected'));
    }
    this.pendingRequests.clear();
    this.requestIdToMessageId.clear();
  }

  /**
   * Create a decision request WITHOUT blocking for the final decision.
   *
   * This method sends the request and waits only for the 'created' acknowledgment,
   * not the final decision. Use this when you need to create a request and return
   * immediately (e.g., in a web UI or when using webhooks).
   *
   * For blocking behavior (wait until decision), use `pauseForHuman()`.
   *
   * @param request - PauseRequest with decision details
   * @param timeoutMs - Maximum milliseconds to wait for creation ack (default: 30000)
   * @returns DecisionResponse with initial status (pending) and requestId
   *
   * @example
   * ```typescript
   * // Creates request and returns immediately (non-blocking)
   * const response = await client.createApprovalRequest({
   *   projectId: 'proj_abc',
   *   policyId: 'pol_xyz',
   *   payload: { action: 'deploy' },
   *   title: 'Approve deployment'
   * });
   * console.log(`Created request: ${response.requestId}`);
   * // Request is now pending, notifications sent to approvers
   * // Check status later with getRequestStatus() or use webhooks
   * ```
   */
  async createApprovalRequest(
    request: PauseRequest,
    timeoutMs: number = 30000
  ): Promise<DecisionResponse> {
    if (!this.connected) {
      await this.connect();
    }

    const messageId = `msg_${this.generateId()}`;

    const message: WebSocketMessage = {
      type: 'pause_for_human',
      id: messageId,
      payload: this.serializeRequest(request),
    };

    return this.sendAndWaitForCreated(messageId, message, timeoutMs);
  }

  /**
   * Pause and wait for human decision via WebSocket.
   *
   * @param request - PauseRequest with decision details
   * @param timeoutMs - Maximum milliseconds to wait (default: use request timeout)
   * @returns DecisionResponse with the final status
   */
  async pauseForHuman(
    request: PauseRequest,
    timeoutMs?: number
  ): Promise<DecisionResponse> {
    if (!this.connected) {
      await this.connect();
    }

    const messageId = `msg_${this.generateId()}`;

    const message: WebSocketMessage = {
      type: 'pause_for_human',
      id: messageId,
      payload: this.serializeRequest(request),
    };

    return this.sendAndWait(messageId, message, timeoutMs || 3600 * 1000);
  }

  /**
   * Get current status of a request.
   */
  async getRequestStatus(requestId: string): Promise<DecisionResponse> {
    if (!this.connected) {
      await this.connect();
    }

    const messageId = `msg_${this.generateId()}`;

    const message: WebSocketMessage = {
      type: 'get_status',
      id: messageId,
      payload: { request_id: requestId },
    };

    return this.sendAndWait(messageId, message, 30000);
  }

  /**
   * Cancel a pending request.
   */
  async cancelRequest(requestId: string): Promise<boolean> {
    if (!this.connected) {
      await this.connect();
    }

    const messageId = `msg_${this.generateId()}`;

    const message: WebSocketMessage = {
      type: 'cancel',
      id: messageId,
      payload: { request_id: requestId },
    };

    try {
      await this.sendAndWait(messageId, message, 30000);
      return true;
    } catch {
      return false;
    }
  }

  private async sendAndWait(
    messageId: string,
    message: WebSocketMessage,
    timeoutMs: number
  ): Promise<DecisionResponse> {
    return new Promise((resolve, reject) => {
      const cleanupMappings = () => {
        this.pendingRequests.delete(messageId);
        // Clean reverse mapping (requestId → messageId) for this message
        for (const [reqId, msgId] of this.requestIdToMessageId) {
          if (msgId === messageId) {
            this.requestIdToMessageId.delete(reqId);
            break;
          }
        }
      };

      const timeout = setTimeout(() => {
        cleanupMappings();
        reject(new DecisionTimeoutError(messageId, timeoutMs));
      }, timeoutMs);

      this.pendingRequests.set(messageId, {
        resolve: (response) => {
          clearTimeout(timeout);
          cleanupMappings();
          resolve(response);
        },
        reject: (error) => {
          clearTimeout(timeout);
          cleanupMappings();
          reject(error);
        },
      });

      this.ws?.send(JSON.stringify(message));
    });
  }

  /**
   * Send message and wait only for 'created' acknowledgment (non-blocking).
   * Used by createApprovalRequest() to return immediately after request is created.
   */
  private async sendAndWaitForCreated(
    messageId: string,
    message: WebSocketMessage,
    timeoutMs: number
  ): Promise<DecisionResponse> {
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        this.pendingRequests.delete(messageId);
        this.resolveOnCreated.delete(messageId);
        reject(new DecisionTimeoutError(messageId, timeoutMs));
      }, timeoutMs);

      // Mark this request to resolve on 'created' instead of 'resolved'
      this.resolveOnCreated.add(messageId);

      this.pendingRequests.set(messageId, {
        resolve: (response) => {
          clearTimeout(timeout);
          this.pendingRequests.delete(messageId);
          this.resolveOnCreated.delete(messageId);
          resolve(response);
        },
        reject: (error) => {
          clearTimeout(timeout);
          this.pendingRequests.delete(messageId);
          this.resolveOnCreated.delete(messageId);
          reject(error);
        },
      });

      this.ws?.send(JSON.stringify(message));
    });
  }

  private handleMessage(message: WebSocketMessage): void {
    const { type, id, payload } = message;

    if (type === 'error' && id) {
      const pending = this.pendingRequests.get(id);
      if (pending) {
        pending.reject(new WebSocketError(payload.message, payload.code));
      }
      return;
    }

    if (type === 'created' && id) {
      // Track server request_id → client message_id for async resolution
      if (payload.request_id) {
        this.requestIdToMessageId.set(payload.request_id, id);
      }
      const pending = this.pendingRequests.get(id);
      if (pending) {
        // Check if this request should resolve on 'created' (non-blocking mode)
        if (this.resolveOnCreated.has(id)) {
          pending.resolve(this.deserializeResponse(payload));
        }
        // Otherwise, wait for 'resolved' message (blocking mode)
      }
      return;
    }

    if (type === 'status' || type === 'cancelled') {
      // These are acknowledgments - handled by their respective methods
      return;
    }

    if (type === 'resolved') {
      // Find matching pending request
      if (id && this.pendingRequests.has(id)) {
        const pending = this.pendingRequests.get(id)!;
        pending.resolve(this.deserializeResponse(payload));
      } else {
        // Server push (id is null) - match by request_id via the mapping
        const requestId = payload.request_id;
        const messageId = requestId ? this.requestIdToMessageId.get(requestId) : undefined;
        if (messageId && this.pendingRequests.has(messageId)) {
          const pending = this.pendingRequests.get(messageId)!;
          this.requestIdToMessageId.delete(requestId);
          pending.resolve(this.deserializeResponse(payload));
        }
      }
    }
  }

  private handleDisconnect(): void {
    this.connected = false;
    this.stopHeartbeat();

    // Signal all pending requests
    for (const pending of this.pendingRequests.values()) {
      pending.reject(new ConnectionError('WebSocket disconnected'));
    }
    this.pendingRequests.clear();
    this.requestIdToMessageId.clear();
  }

  private startHeartbeat(): void {
    this.heartbeatTimer = setInterval(() => {
      if (this.ws?.readyState === 1) {
        try {
          // ws library (Node.js) supports native ping frames
          if (typeof (this.ws as any).ping === 'function') {
            (this.ws as any).ping();
          }
        } catch {
          // Ignore ping errors
        }
      }
    }, this.heartbeatInterval);
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private generateId(): string {
    return Math.random().toString(36).substring(2, 14);
  }

  private serializeRequest(request: PauseRequest): Record<string, any> {
    return {
      project_id: request.projectId,
      policy_id: request.policyId,
      payload: request.payload,
      title: request.title,
      description: request.description,
      urgency: request.urgency,
      callback_url: request.callbackUrl,
      callback_secret: request.callbackSecret,
      callback_events: request.callbackEvents,
      pii_fields: request.piiFields,
      metadata: request.metadata,
    };
  }

  private deserializeResponse(data: Record<string, any>): DecisionResponse {
    return {
      requestId: data.request_id,
      status: data.status as RequestStatus,
      createdAt: data.created_at,
      expiresAt: data.expires_at,
      assignees: data.assignees,
      decision: data.decision?.decision || data.decision,
      decidedBy: data.decided_by || data.decision?.decided_by,
      decidedAt: data.decided_at || data.decision?.decided_at,
      comment: data.comment || data.decision?.comment,
    };
  }
}

// Convenience alias
export const WebSocketClient = LassareWebSocketClient;
