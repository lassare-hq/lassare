/**
 * Webhook TypeScript Types
 *
 * Types for company-level webhooks used by system approvers.
 * Added bidirectional webhook authentication configuration.
 */

// Authentication mode type
export type WebhookAuthMode = 'shared_secret' | 'separate_credentials';

// Outbound authentication type
export type OutboundAuthType = 'none' | 'api_key' | 'bearer_token' | 'hmac';

// Webhook type
export type WebhookType = 'notification' | 'system_approver';

// Payload template interface
export interface PayloadTemplate {
  template: string; // JSON template string with {{variable}} placeholders
  variables?: string[]; // Available variables for autocomplete
}

// Callback configuration interface
export interface CallbackConfig {
  // Required fields (always included in callback)
  requiredFields: ('request_id' | 'decision')[];
  // Optional fields (user can choose to include)
  optionalFields: ('decided_by' | 'reason' | 'metadata')[];
  // Selected optional fields
  selectedOptionalFields?: ('decided_by' | 'reason' | 'metadata')[];
}

// Webhook model (matches backend Pydantic model)
export interface Webhook {
  webhookId: string;
  companyId: string;
  // projectId is now optional (legacy support)
  projectId?: string;
  // Display name and description
  displayName: string;
  description?: string;
  url: string;
  events: string[];
  enabled: boolean;
  isDeleted?: boolean;
  deletedAt?: string;
  circuitBreakerOpen: boolean;
  failureCount: number;
  lastFailureAt?: string;
  lastSuccessAt?: string;
  createdAt: string;
  updatedAt: string;
  totalDeliveries: number;
  successfulDeliveries: number;
  failedDeliveries: number;
  // Phase 42b - Authentication configuration
  authMode?: WebhookAuthMode;
  outboundAuthType?: OutboundAuthType;
  outboundAuthValue?: string; // Encrypted, never returned in list view
  outboundAuthHeader?: string;
  callbackSecret?: string; // Never returned (only shown once on creation)
  callbackUrl?: string;
  useOutboundSecretForCallback?: boolean;
  requireTimestamp?: boolean;
  timestampToleranceSeconds?: number;
  // Phase 42b corrections - Additional fields
  webhookType?: WebhookType;
  payloadTemplate?: string; // JSON template string with {{variable}} placeholders
  callbackRequiredFields?: string[]; // Required callback parameters
  callbackOptionalFields?: string[]; // Optional callback parameters (user selected)
}

// Webhook with project info (for list display)
export interface WebhookWithProject extends Webhook {
  projectName?: string;
  environmentId?: string;
}

// Create webhook request
export interface WebhookCreateRequest {
  displayName: string;
  description?: string;
  url: string;
  events: string[];
  // Phase 42b - Authentication configuration
  authMode?: WebhookAuthMode;
  outboundAuthType?: OutboundAuthType;
  outboundAuthValue?: string;
  outboundAuthHeader?: string;
  requireTimestamp?: boolean;
  timestampToleranceSeconds?: number;
  // Phase 42b corrections
  webhookType?: WebhookType;
  payloadTemplate?: string;
  callbackRequiredFields?: string[];
  callbackOptionalFields?: string[];
}

// Update webhook request
export interface WebhookUpdateRequest {
  displayName?: string;
  description?: string;
  url?: string;
  events?: string[];
  enabled?: boolean;
  // Phase 42b - Authentication configuration
  authMode?: WebhookAuthMode;
  outboundAuthType?: OutboundAuthType;
  outboundAuthValue?: string;
  outboundAuthHeader?: string;
  requireTimestamp?: boolean;
  timestampToleranceSeconds?: number;
  // Phase 42b corrections
  webhookType?: WebhookType;
  payloadTemplate?: string;
  callbackRequiredFields?: string[];
  callbackOptionalFields?: string[];
}

// Create webhook response (includes secret shown once)
export interface CreateWebhookResponse {
  webhook: Webhook;
  secret: string; // Outbound secret for HMAC signatures
  // Phase 42b - Callback authentication
  callbackSecret?: string; // Inbound secret for callback authentication (if separate mode)
  callbackUrl?: string; // URL for external systems to send decisions back
}

// List webhooks response
export interface WebhookListResponse {
  webhooks: WebhookWithProject[];
  total: number;
}

// Delivery log entry
export interface DeliveryLog {
  logId: string;
  webhookId: string;
  projectId?: string;
  requestId?: string;
  eventType: string;
  status: 'success' | 'failure';
  httpStatusCode?: number;
  responseTimeMs?: number;
  errorMessage?: string;
  attemptNumber: number;
  createdAt: string;
  deliveredAt?: string;
  source?: string;
}

// Delivery logs response
export interface DeliveryLogListResponse {
  logs: DeliveryLog[];
  total: number;
  nextToken?: string;
}

// Test webhook response
export interface TestWebhookResponse {
  success: boolean;
  message: string;
  testId: string;
  deliveryTimeMs?: number;
  statusCode?: number;
}

// Reset stats response
export interface ResetStatsResponse {
  success: boolean;
  message: string;
  statsReset: boolean;
  testLogsDeleted: number;
}

// Valid webhook event types
export const WEBHOOK_EVENT_TYPES = ['approved', 'rejected', 'expired', 'pending', 'all'] as const;
export type WebhookEventType = typeof WEBHOOK_EVENT_TYPES[number];

// Helper functions
export function getWebhookStatusColor(webhook: Webhook): string {
  if (webhook.isDeleted) return 'default';
  if (webhook.circuitBreakerOpen) return 'error';
  if (!webhook.enabled) return 'warning';
  return 'success';
}

export function getWebhookStatusLabel(webhook: Webhook): string {
  if (webhook.isDeleted) return 'Deleted';
  if (webhook.circuitBreakerOpen) return 'Circuit Breaker Open';
  if (!webhook.enabled) return 'Disabled';
  return 'Active';
}

export function getEventTypeLabel(event: string): string {
  switch (event) {
    case 'approved':
      return 'Approved';
    case 'rejected':
      return 'Rejected';
    case 'expired':
      return 'Expired';
    case 'pending':
      return 'Pending';
    case 'all':
      return 'All Events';
    default:
      return event;
  }
}
