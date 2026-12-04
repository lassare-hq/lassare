/**
 * Approver Types
 *
 * TypeScript types for Approver Directory and Policy Management.
 * Matches backend models in portal/backend/src/models/approver.py and policy.py
 */

// ============================================================================
// Approver Types
// ============================================================================

/**
 * Approver type classification
 * - person: Traditional approver - notified via email/Slack, approves directly
 * - system: External system integration - receives webhook notification
 */
export type ApproverType = 'person' | 'system';

export type ApproverStatus =
  | 'draft'
  | 'pending_verify'
  | 'verified'
  | 'expired'
  | 'declined'
  | 'removed';

// Added teams_user and teams_channel for Microsoft Teams integration
export type ChannelType = 'email' | 'slack_user' | 'slack_channel' | 'teams_user' | 'teams_channel';

export type ChannelStatus =
  | 'pending'
  | 'verification_sent'
  | 'verified'
  | 'failed'
  | 'expired'
  | 'declined';

export interface ApproverChannel {
  channelType: ChannelType;
  channelId: string;
  status: ChannelStatus;
  verificationSentAt?: string;
  verifiedAt?: string;
  errorMessage?: string;
  // Slack-specific fields (populated for slack_user and slack_channel types)
  slackDisplayName?: string;
  slackHandle?: string;
  // Teams-specific fields (populated for teams_user and teams_channel types)
  teamsDisplayName?: string;
  teamsTenantId?: string;
  teamsTeamId?: string;  // For teams_channel only
  // Primary channel designation for fallback ordering
  isPrimary?: boolean;
}

/**
 * Environment scope for approvers and webhooks
 * - null/undefined: Global (available in all environments)
 * - 'staging': Only available in staging projects
 * - 'production': Only available in production projects
 */
export type EnvironmentId = 'staging' | 'production' | null;

export interface Approver {
  approverId: string;
  companyId: string;
  displayName: string;
  /**
   * Approver type - 'person' (default) or 'system'
   * - person: Uses channels[] for notification (email, Slack)
   * - system: Uses webhookId for notification (external systems)
   */
  approverType: ApproverType;
  /**
   * Webhook ID for system approvers
   * Only used when approverType === 'system'
   */
  webhookId?: string;
  /**
   * Webhook display name (for UX)
   * Populated from webhook configuration for system approvers
   */
  webhookName?: string;
  /**
   * Notification channels for person approvers
   * Must be empty for system approvers
   */
  channels: ApproverChannel[];
  status: ApproverStatus;
  createdAt: string;
  createdBy: string;
  updatedAt?: string;
  verifiedAt?: string;
  notes?: string;
  /**
   * Environment scope for this approver
   * - null/undefined: Global (available in all environments)
   * - 'staging': Only available in staging projects
   * - 'production': Only available in production projects
   * Note: System approvers inherit environment from their webhook
   */
  environmentId?: EnvironmentId;
  /**
   * ID of linked approver (for promotion tracking)
   * Used to connect staging and production versions of the same approver
   */
  linkedApproverId?: string;
}

export interface CreateApproverRequest {
  approverId: string;
  displayName: string;
  /**
   * Approver type - defaults to 'person' if not specified
   */
  approverType?: ApproverType;
  /**
   * Webhook ID - required for system approvers
   */
  webhookId?: string;
  /**
   * Channels - required for person approvers, must be empty for system
   */
  channels: {
    channelType: ChannelType;
    channelId: string;
    isPrimary?: boolean;
  }[];
  notes?: string;
  /**
   * Environment scope (for person approvers only)
   * System approvers inherit environment from their webhook
   */
  environmentId?: EnvironmentId;
}

export interface UpdateApproverRequest {
  displayName?: string;
  notes?: string;
  /**
   * Webhook ID - can be updated for system approvers
   * Cannot change approverType after creation
   */
  webhookId?: string;
  channels?: {
    channelType: ChannelType;
    channelId: string;
    isPrimary?: boolean;
  }[];
  /**
   * Environment scope (for person approvers only)
   */
  environmentId?: EnvironmentId;
}

export interface ApproverListResponse {
  approvers: Approver[];
  total: number;
}

export interface ApproverResponse {
  approver: Approver;
}

// ============================================================================
// Policy Types
// ============================================================================

export type UrgencyLevel = 'critical' | 'standard' | 'extended';

/**
 * Escalation configuration - just the approvers list.
 * Timing is now percentage-based (50% reminder, 80% escalation) per urgency level.
 */
export interface EscalationConfig {
  approvers: string[];
}

export interface Policy {
  policyId: string;
  projectId: string;
  companyId: string;
  displayName: string;
  description?: string;
  approvers: string[];
  escalation?: EscalationConfig;
  urgency: UrgencyLevel;
  /** Whether to send reminder notifications before escalation (default: true) */
  reminderEnabled: boolean;
  isDefault: boolean;
  /** True if policy has at least one System (webhook) approver */
  hasSystemApprover?: boolean;
  createdAt: string;
  createdBy: string;
  updatedAt?: string;
}

export interface CreatePolicyRequest {
  policyId: string;
  displayName: string;
  description?: string;
  approvers: string[];
  escalation?: {
    approvers: string[];
  };
  urgency?: UrgencyLevel;
  reminderEnabled?: boolean;
  isDefault?: boolean;
}

export interface UpdatePolicyRequest {
  displayName?: string;
  description?: string;
  approvers?: string[];
  escalation?: {
    approvers: string[];
  };
  urgency?: UrgencyLevel;
  reminderEnabled?: boolean;
  isDefault?: boolean;
}

export interface PolicyListResponse {
  policies: Policy[];
  total: number;
}

export interface PolicyValidationResponse {
  policyId: string;
  valid: boolean;
  invalidApprovers: {
    approverId: string;
    reason: string;
  }[];
  warnings: {
    approverId: string;
    reason: string;
  }[];
}

// ============================================================================
// Helper Functions
// ============================================================================

export function getApproverStatusColor(status: ApproverStatus): string {
  switch (status) {
    case 'verified':
      return 'success';
    case 'pending_verify':
      return 'processing';
    case 'draft':
      return 'default';
    case 'expired':
    case 'declined':
      return 'warning';
    case 'removed':
      return 'error';
    default:
      return 'default';
  }
}

export function getApproverStatusIcon(status: ApproverStatus): string {
  switch (status) {
    case 'verified':
      return 'check-circle';
    case 'pending_verify':
      return 'clock-circle';
    case 'draft':
      return 'edit';
    case 'expired':
      return 'exclamation-circle';
    case 'declined':
      return 'close-circle';
    case 'removed':
      return 'delete';
    default:
      return 'question-circle';
  }
}

export function getApproverStatusLabel(status: ApproverStatus): string {
  switch (status) {
    case 'verified':
      return 'Verified';
    case 'pending_verify':
      return 'Pending Verification';
    case 'draft':
      return 'Draft';
    case 'expired':
      return 'Expired';
    case 'declined':
      return 'Declined';
    case 'removed':
      return 'Removed';
    default:
      return status;
  }
}

export function getChannelTypeLabel(type: ChannelType): string {
  switch (type) {
    case 'email':
      return 'Email';
    case 'slack_user':
      return 'Slack DM';
    case 'slack_channel':
      return 'Slack Channel';
    // Microsoft Teams channel types
    case 'teams_user':
      return 'Teams DM';
    case 'teams_channel':
      return 'Teams Channel';
    default:
      return type;
  }
}

export function getChannelStatusColor(status: ChannelStatus): string {
  switch (status) {
    case 'verified':
      return 'success';
    case 'verification_sent':
    case 'pending':
      return 'processing';
    case 'failed':
    case 'declined':
      return 'error';
    case 'expired':
      return 'warning';
    default:
      return 'default';
  }
}

export function getUrgencyLabel(urgency: UrgencyLevel): string {
  switch (urgency) {
    case 'critical':
      return 'Critical (10 min)';
    case 'standard':
      return 'Standard (2.5 hrs)';
    case 'extended':
      return 'Extended (48 hrs)';
    default:
      return urgency;
  }
}

export function getUrgencyColor(urgency: UrgencyLevel): string {
  switch (urgency) {
    case 'critical':
      return 'red';
    case 'standard':
      return 'blue';
    case 'extended':
      return 'green';
    default:
      return 'default';
  }
}

// Helper functions for ApproverType
export function getApproverTypeLabel(type: ApproverType): string {
  switch (type) {
    case 'person':
      return 'Person';
    case 'system':
      return 'System (Webhook)';
    default:
      return type;
  }
}

export function getApproverTypeIcon(type: ApproverType): string {
  switch (type) {
    case 'person':
      return 'user';
    case 'system':
      return 'api';
    default:
      return 'question-circle';
  }
}

export function getApproverTypeColor(type: ApproverType): string {
  switch (type) {
    case 'person':
      return 'blue';
    case 'system':
      return 'purple';
    default:
      return 'default';
  }
}

export function isPersonApprover(approver: Approver): boolean {
  return approver.approverType === 'person' || !approver.approverType;
}

export function isSystemApprover(approver: Approver): boolean {
  return approver.approverType === 'system';
}

// ============================================================================
// Environment-Scoped Resources Helper Functions
// ============================================================================

/**
 * Get human-readable label for environment
 * Context-aware labels:
 * - Badge: "Global" (concise)
 * - Dropdowns use ENVIRONMENT_OPTIONS with "All Environments" (explicit)
 * - Forms use ENVIRONMENT_CREATE_OPTIONS with "All Environments (Global)" (very explicit)
 */
export function getEnvironmentLabel(environmentId: EnvironmentId | undefined | string): string {
  switch (environmentId) {
    case 'staging':
      return 'Staging';
    case 'production':
      return 'Production';
    case 'all':  // API keys use 'all' string
    case null:
    case undefined:
      return 'Global';
    default:
      return String(environmentId);
  }
}

/**
 * Get Ant Design badge color for environment
 */
export function getEnvironmentColor(environmentId: EnvironmentId | undefined | string): string {
  switch (environmentId) {
    case 'staging':
      return 'blue';
    case 'production':
      return 'red';
    case 'all':  // API keys use 'all' string
    case null:
    case undefined:
      return 'purple';  // Distinct color for global/ALL environments
    default:
      return 'default';
  }
}

/**
 * Check if an approver is compatible with a project's environment
 * Global approvers (environmentId=null) are compatible with all environments
 */
export function isApproverEnvironmentCompatible(
  approver: Approver,
  projectEnvironment: 'staging' | 'production'
): boolean {
  // Global approvers are compatible with all environments
  if (!approver.environmentId) {
    return true;
  }
  // Otherwise must match exactly
  return approver.environmentId === projectEnvironment;
}

/**
 * Get effective environment for an approver
 * Person approvers use their own environmentId
 * System approvers inherit from their webhook
 */
export function getApproverEffectiveEnvironment(
  approver: Approver,
  webhookEnvironmentId?: EnvironmentId
): EnvironmentId | undefined {
  if (isSystemApprover(approver)) {
    return webhookEnvironmentId;
  }
  return approver.environmentId;
}

/**
 * Check if approver can be promoted (must be staging-scoped and verified)
 */
export function canPromoteApprover(approver: Approver): boolean {
  return (
    approver.environmentId === 'staging' &&
    approver.status === 'verified' &&
    !approver.linkedApproverId // Not already linked to production
  );
}

/**
 * Promotion workflow request types
 */
export interface PromoteApproverRequest {
  productionApproverId?: string;
  copyChannels?: boolean;
}

export interface PromoteApproverResponse {
  stagingApprover: Approver;
  productionApprover: Approver;
  message: string;
}

export interface CompatibleApproversResponse {
  approvers: Approver[];
  total: number;
  environment: 'staging' | 'production';
}
