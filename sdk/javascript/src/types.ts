/**
 * Lassare TypeScript/JavaScript SDK Types
 *
 * Type definitions for Lassare API requests and responses.
 */

/**
 * Urgency levels for decision requests.
 */
export enum Urgency {
  /** Critical: 10min total (2min reminder, 5min escalation, +5min expiry) */
  CRITICAL = "critical",
  /** Standard: 2.5hr total (15min reminder, 1hr escalation, +1.5hr expiry) */
  STANDARD = "standard",
  /** Extended: 48hr total (1hr reminder, 24hr escalation, +24hr expiry) */
  EXTENDED = "extended",
}

/**
 * Status of a decision request.
 */
export enum RequestStatus {
  PENDING = "pending",
  APPROVED = "approved",
  REJECTED = "rejected",
  EXPIRED = "expired",
}

/**
 * Request payload for pausing an agent workflow for human decision.
 *
 * Uses policy-based routing via Portal's Approver Directory.
 */
export interface PauseRequest {
  /** Project identifier (required) */
  projectId: string;
  /** Policy ID from Portal's Approver Directory (optional, falls back to default policy) */
  policyId?: string;
  /** Structured data for the decision context (required, max 100KB) */
  payload: Record<string, any>;
  /** Brief description of the decision (optional, max 100 chars) */
  title?: string;
  /** Detailed context for the approver (optional, max 500 chars) */
  description?: string;
  /** Key-value pairs for display (optional, max 5 pairs) */
  metadata?: Record<string, string>;
  /** Urgency level (optional, defaults to policy or "standard") */
  urgency?: Urgency;
  /** List of field names in payload to redact as PII (optional) */
  piiFields?: string[];
  /** URL for decision/expiry notifications (optional) */
  callbackUrl?: string;
  /** HMAC secret for callback signature verification (optional) */
  callbackSecret?: string;
  /** Event types to notify (optional, default: ["decided", "expired"]) */
  callbackEvents?: Array<"decided" | "expired">;
}

/**
 * Response from submitting a pause request or retrieving request status.
 */
export interface DecisionResponse {
  /** Unique identifier for the decision request */
  requestId: string;
  /** Current status of the request */
  status: RequestStatus;
  /** ISO 8601 timestamp of request creation */
  createdAt: string;
  /** ISO 8601 timestamp when request expires */
  expiresAt: string;
  /** List of approvers who were notified (from pause request only) */
  assignees?: string[];
  /** The human's decision (if decided) */
  decision?: "approved" | "rejected";
  /** Who made the decision (if decided) */
  decidedBy?: string;
  /** When the decision was made (if decided) */
  decidedAt?: string;
  /** Optional comment from the approver */
  comment?: string;
}

/**
 * Error response from the Lassare API.
 */
export interface ErrorResponse {
  /** Error code (e.g., "VALIDATION_ERROR", "NOT_FOUND") */
  error: string;
  /** Human-readable error message */
  message: string;
  /** Optional request ID for debugging */
  requestId?: string;
}

/**
 * Configuration options for LassareClient.
 */
export interface ClientOptions {
  /** Base URL for the Lassare Gateway API (default: https://api.lassare.com) */
  apiUrl?: string;
  /** JWT authentication token with company_id claim */
  apiToken: string;
  /** Request timeout in milliseconds (default: 30000) */
  timeout?: number;
}

/**
 * Options for pauseForHuman() polling behavior.
 */
export interface PauseOptions {
  /** Milliseconds between status checks (default: 5000) */
  pollIntervalMs?: number;
  /** Maximum milliseconds to wait for decision (default: undefined = wait until expiry) */
  timeoutMs?: number;
}
