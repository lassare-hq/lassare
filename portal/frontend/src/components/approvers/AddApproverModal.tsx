/**
 * Add Approver Modal
 * Updated: Phase 48 - Company-level email verification badge
 * Updated: Phase 47 - Microsoft Teams channel support
 *
 * Modal for adding a new approver to the company directory.
 *
 * Features:
 * - Approver ID input (slug format)
 * - Display name input
 * - Approver type selector (person vs system)
 * - Channel configuration for person approvers (email, Slack, Teams)
 * - Webhook selector for system approvers
 * - Optional notes
 * - Validation feedback
 * - Slack validation - warns if company Slack not configured
 * - Slack ID validation - validates Slack IDs against Slack API
 * - Microsoft Teams channels - teams_user (DM) and teams_channel
 * - Shows "(verified)" badge for emails already verified at company level
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Modal,
  Form,
  Input,
  Button,
  App,
  Space,
  Typography,
  Alert,
  Divider,
  Select,
  Spin,
  Tooltip,
  Tag,
} from 'antd';
import {
  UserAddOutlined,
  MailOutlined,
  SlackOutlined,
  InfoCircleOutlined,
  PlusOutlined,
  DeleteOutlined,
  WarningOutlined,
  SettingOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  SearchOutlined,
  StarOutlined,
  StarFilled,
  UserOutlined,
  ApiOutlined,
  ExclamationCircleOutlined,
  PauseCircleOutlined,
} from '@ant-design/icons';
import TeamsIcon from '@/components/icons/TeamsIcon';  // Microsoft Teams icon
import api from '@/services/api-client';
import type { ChannelType, ApproverType, EnvironmentId } from '@/types/approver';
import { ENVIRONMENT_CREATE_OPTIONS } from '@/components/EnvironmentBadge';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text } = Typography;
const { TextArea } = Input;

// Slack validation result interface
interface SlackValidationResult {
  valid: boolean;
  type?: string;
  displayName?: string;
  handle?: string;
  error?: string;
}

interface AddApproverModalProps {
  open: boolean;
  onCancel: () => void;
  onSuccess: (approverId?: string) => void;
  initialEnvironment?: EnvironmentId; // Default environment when modal opens
  lockedType?: ApproverType; // Lock approver type (for wizard - must match staging)
  lockedEnvironment?: EnvironmentId; // Lock environment (for wizard - only production)
  autoVerify?: boolean; // Auto-verify approver (for promotion wizard - skip verification step)
}

interface ChannelInput {
  channelType: ChannelType;
  channelId: string;
  // Slack validation state
  slackValidation?: SlackValidationResult;
  slackValidating?: boolean;
  // Primary channel designation
  isPrimary?: boolean;
}

interface ApproverFormData {
  approverId: string;
  displayName: string;
  notes?: string;
}

// Approver type options
const APPROVER_TYPE_OPTIONS = [
  {
    value: 'person',
    label: 'Person',
    icon: <UserOutlined />,
    description: 'Human approver notified via email or Slack',
  },
  {
    value: 'system',
    label: 'System (Webhook)',
    icon: <ApiOutlined />,
    description: 'External system (ServiceNow, Jira) notified via webhook',
  },
];

// Webhook interface (updated for company-level webhooks)
interface Webhook {
  webhookId: string;
  displayName: string;  // Display name for better UX
  description?: string; // Optional description
  url: string;
  enabled: boolean;
  circuitBreakerOpen?: boolean;
  environmentId?: string | null;
  events: string[];
}

// Helper to get webhook status for display
const getWebhookStatus = (webhook: Webhook): 'active' | 'inactive' | 'error' => {
  if (webhook.circuitBreakerOpen) return 'error';
  return webhook.enabled ? 'active' : 'inactive';
};

const CHANNEL_TYPE_OPTIONS = [
  {
    value: 'email',
    label: 'Email',
    icon: <MailOutlined />,
    placeholder: 'approver@example.com',
  },
  {
    value: 'slack_user',
    label: 'Slack DM',
    icon: <SlackOutlined />,
    placeholder: 'U0123456789',
  },
  {
    value: 'slack_channel',
    label: 'Slack Channel',
    icon: <SlackOutlined />,
    placeholder: 'C0123456789',
  },
  // Microsoft Teams channel types
  {
    value: 'teams_user',
    label: 'Teams DM',
    icon: <TeamsIcon />,
    placeholder: 'user@company.com or Azure AD User ID',
  },
  {
    value: 'teams_channel',
    label: 'Teams Channel',
    icon: <TeamsIcon />,
    placeholder: '19:xxx@thread.tacv2',
  },
];

// Interface for company Slack config
interface SlackConfig {
  workspaceId: string | null;
  configured: boolean;
  appInstalled: boolean;
}

// Interface for company Teams config
interface TeamsConfig {
  tenantId: string | null;
  tenantName: string | null;
  configured: boolean;
  appInstalled: boolean;
}

export default function AddApproverModal({
  open,
  onCancel,
  onSuccess,
  initialEnvironment = 'staging',
  lockedType,
  lockedEnvironment,
  autoVerify = false,
}: AddApproverModalProps): React.JSX.Element {
  const { message, modal } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [channels, setChannels] = useState<ChannelInput[]>([
    { channelType: 'email', channelId: '', isPrimary: true },
  ]);

  // Approver type state (use lockedType if provided, otherwise default to 'person')
  const [approverType, setApproverType] = useState<ApproverType>(lockedType || 'person');
  const [selectedWebhookId, setSelectedWebhookId] = useState<string | null>(null);
  const [availableWebhooks, setAvailableWebhooks] = useState<Webhook[]>([]);
  const [loadingWebhooks, setLoadingWebhooks] = useState(false);

  // Environment scope state (for person approvers, use locked if provided)
  const [environmentId, setEnvironmentId] = useState<EnvironmentId>(lockedEnvironment || initialEnvironment);

  // Reset environment to initialEnvironment when modal opens
  useEffect(() => {
    if (open) {
      setEnvironmentId(initialEnvironment);
    }
  }, [open, initialEnvironment]);

  // Track company Slack configuration
  const [slackConfig, setSlackConfig] = useState<SlackConfig | null>(null);
  const [loadingSlackConfig, setLoadingSlackConfig] = useState(false);

  // Track company Teams configuration
  const [teamsConfig, setTeamsConfig] = useState<TeamsConfig | null>(null);
  const [loadingTeamsConfig, setLoadingTeamsConfig] = useState(false);

  // Track company-level verified emails
  const [verifiedEmails, setVerifiedEmails] = useState<Set<string>>(new Set());

  // Fetch Slack config when modal opens (always re-fetch to get latest)
  // Also fetch webhooks for system approvers
  // Also fetch verified emails
  // Also fetch Teams config
  useEffect(() => {
    if (open) {
      fetchSlackConfig();
      fetchTeamsConfig();
      fetchWebhooks();
      fetchVerifiedEmails();
    }
  }, [open]);

  // Fetch company-level verified emails
  const fetchVerifiedEmails = async () => {
    try {
      const response = await api.get('/companies/me/verified-emails');
      const emails = response.data.verifiedEmails || [];
      const emailSet = new Set<string>(emails.map((ve: { email: string }) => ve.email.toLowerCase()));
      setVerifiedEmails(emailSet);
    } catch {
      // Verified emails endpoint may not be accessible, ignore
      setVerifiedEmails(new Set());
    }
  };

  // Check if email is verified at company level
  const isEmailVerified = (email: string): boolean => {
    return verifiedEmails.has(email.toLowerCase().trim());
  };

  const fetchSlackConfig = async () => {
    setLoadingSlackConfig(true);
    try {
      const response = await api.get('/companies/me/slack');
      setSlackConfig(response.data);
    } catch (error) {
      // Slack config may not exist, set as not configured
      setSlackConfig({ workspaceId: null, configured: false, appInstalled: false });
    } finally {
      setLoadingSlackConfig(false);
    }
  };

  // Fetch Teams config
  const fetchTeamsConfig = async () => {
    setLoadingTeamsConfig(true);
    try {
      const response = await api.get('/companies/me/teams');
      setTeamsConfig(response.data);
    } catch (error) {
      // Teams config may not exist, set as not configured
      setTeamsConfig({ tenantId: null, tenantName: null, configured: false, appInstalled: false });
    } finally {
      setLoadingTeamsConfig(false);
    }
  };

  // Fetch available webhooks for system approvers
  const fetchWebhooks = async () => {
    setLoadingWebhooks(true);
    try {
      // Fetch webhooks across all projects for this company
      const response = await api.get('/webhooks');
      setAvailableWebhooks(response.data.webhooks || []);
    } catch (error) {
      // Webhooks may not be configured yet
      setAvailableWebhooks([]);
    } finally {
      setLoadingWebhooks(false);
    }
  };

  // Check if any Slack channels are configured
  const hasSlackChannels = channels.some(
    c => c.channelType === 'slack_user' || c.channelType === 'slack_channel'
  );
  const slackNotConfigured = hasSlackChannels && !slackConfig?.configured;

  // Check if any Teams channels are configured
  const hasTeamsChannels = channels.some(
    c => c.channelType === 'teams_user' || c.channelType === 'teams_channel'
  );
  const teamsNotConfigured = hasTeamsChannels && !teamsConfig?.configured;

  const handleSubmit = async (values: ApproverFormData) => {
    // Validate based on approver type
    if (approverType === 'system') {
      // System approver validation
      if (!selectedWebhookId) {
        message.error('Please select a webhook for this system approver');
        return;
      }
    } else {
      // Person approver validation
      // Filter out empty channels
      const validChannels = channels.filter(c => c.channelId.trim() !== '');

      if (validChannels.length === 0) {
        message.error('At least one notification channel is required');
        return;
      }

      // Block submission if Slack channels without Slack config
      const hasSlackInValidChannels = validChannels.some(
        c => c.channelType === 'slack_user' || c.channelType === 'slack_channel'
      );
      if (hasSlackInValidChannels && !slackConfig?.configured) {
        message.error(
          'Please configure Slack integration in Company Settings before adding Slack channels, or remove the Slack channels.'
        );
        return;
      }

      // Block submission if Teams channels without Teams config
      const hasTeamsInValidChannels = validChannels.some(
        c => c.channelType === 'teams_user' || c.channelType === 'teams_channel'
      );
      if (hasTeamsInValidChannels && !teamsConfig?.configured) {
        message.error(
          'Please configure Microsoft Teams integration in Company Settings before adding Teams channels, or remove the Teams channels.'
        );
        return;
      }

      // Block submission if Slack channels aren't validated
      if (hasUnvalidatedSlackChannels()) {
        message.error(
          'Please validate all Slack IDs before adding the approver. Click the "Verify" button next to each Slack channel.'
        );
        return;
      }
    }

    // Transform channels to API format (only for person approvers)
    const validChannels = channels.filter(c => c.channelId.trim() !== '');
    const apiChannels = approverType === 'person' ? validChannels.map(c => {
      const base: Record<string, string | boolean> = { type: c.channelType };
      if (c.channelType === 'email') {
        base.email = c.channelId;
      } else if (c.channelType === 'slack_user') {
        base.slackUserId = c.channelId;
        // Include workspace ID from company Slack config
        if (slackConfig?.workspaceId) {
          base.slackWorkspaceId = slackConfig.workspaceId;
        }
      } else if (c.channelType === 'slack_channel') {
        base.slackChannelId = c.channelId;
        // Include workspace ID from company Slack config
        if (slackConfig?.workspaceId) {
          base.slackWorkspaceId = slackConfig.workspaceId;
        }
      }
      // Microsoft Teams channels
      else if (c.channelType === 'teams_user') {
        base.teamsUserId = c.channelId;
        // Include tenant ID from company Teams config
        if (teamsConfig?.tenantId) {
          base.teamsTenantId = teamsConfig.tenantId;
        }
      } else if (c.channelType === 'teams_channel') {
        base.teamsChannelId = c.channelId;
        // Include tenant ID from company Teams config
        if (teamsConfig?.tenantId) {
          base.teamsTenantId = teamsConfig.tenantId;
        }
      }
      // Include primary channel flag
      if (c.isPrimary) {
        base.isPrimary = true;
      }
      return base;
    }) : [];

    setLoading(true);
    try {
      // Build request based on approver type
      const requestBody: Record<string, any> = {
        approverId: values.approverId,
        displayName: values.displayName,
        approverType: approverType,
        channels: apiChannels,
      };

      // Add webhookId for system approvers (camelCase for backend alias)
      if (approverType === 'system') {
        requestBody.webhookId = selectedWebhookId;
      }

      // Add environmentId for person approvers (camelCase for backend alias)
      if (approverType === 'person') {
        requestBody.environmentId = environmentId;
        console.log('[DEBUG] Creating person approver with environmentId:', environmentId);
      }

      // Auto-verify flag for promotion wizard
      if (autoVerify) {
        requestBody.autoVerify = true;
      }

      console.log('[DEBUG] Request body:', requestBody);
      const response = await api.post('/approvers', requestBody);

      const approverId = response.data.approverId;
      message.success('Approver added successfully');

      // Reset form helper
      const resetForm = () => {
        form.resetFields();
        setChannels([{ channelType: 'email', channelId: '', isPrimary: true }]);
        setApproverType(lockedType || 'person');
        setSelectedWebhookId(null);
        setEnvironmentId(lockedEnvironment || initialEnvironment);
      };

      // Handle post-creation flow based on approver type
      if (approverType === 'system') {
        // Check if selected webhook has issues
        const selectedWebhook = availableWebhooks.find(w => w.webhookId === selectedWebhookId);
        const webhookStatus = selectedWebhook ? getWebhookStatus(selectedWebhook) : 'active';
        const isWebhookDisabled = webhookStatus === 'inactive';
        const isWebhookFailing = webhookStatus === 'error';

        // If webhook is disabled, ask user if they want to enable it first
        if (isWebhookDisabled) {
          modal.confirm({
            title: 'Webhook is Disabled',
            icon: <ExclamationCircleOutlined style={{ color: '#fa8c16' }} />,
            content: (
              <div>
                <p>The system approver has been created, but the selected webhook is currently <strong>disabled</strong>.</p>
                <p>Would you like to enable the webhook now? You can then test it to verify the approver.</p>
              </div>
            ),
            okText: 'Enable & Test',
            cancelText: 'Keep Disabled',
            onOk: async () => {
              try {
                // Enable the webhook first
                await api.put(`/webhooks/${selectedWebhookId}`, { enabled: true });
                message.success('Webhook enabled');

                // Then test it
                const testResponse = await api.post(`/webhooks/${selectedWebhookId}/test`);
                const result = testResponse.data;
                if (result.success) {
                  message.success(`Webhook test successful (HTTP ${result.statusCode}). Approver verified!`);
                  try {
                    // Use verify-webhook endpoint for system approvers
                    await api.post(`/approvers/${approverId}/verify-webhook`, {
                      success: true,
                      responseCode: result.statusCode,
                    });
                  } catch {
                    console.log('Auto-verification may have occurred');
                  }
                } else {
                  message.warning(result.message || 'Webhook test failed. Approver remains in draft status.');
                }
              } catch (err: any) {
                message.error(err.message || 'Failed to enable/test webhook');
              }
              resetForm();
              onSuccess(approverId);
            },
            onCancel: () => {
              message.info('Approver created. Enable the webhook when ready to test.');
              resetForm();
              onSuccess(approverId);
            },
          });
        } else {
          // Webhook is active or failing (circuit breaker) - offer to test
          modal.confirm({
            title: 'Test Webhook Now?',
            content: (
              <div>
                <p>The system approver has been created in <strong>draft</strong> status.</p>
                {isWebhookFailing && (
                  <Alert
                    message="Webhook Circuit Breaker Open"
                    description="This webhook is currently failing. Testing may help reset the circuit breaker if the issue is resolved."
                    type="warning"
                    showIcon
                    style={{ marginBottom: 12 }}
                  />
                )}
                <p>
                  Would you like to test the webhook now? A successful test will verify
                  the approver so it can be assigned to policies.
                </p>
              </div>
            ),
            okText: 'Test Now',
            cancelText: 'Later',
            onOk: async () => {
              try {
                // Test the webhook
                const testResponse = await api.post(`/webhooks/${selectedWebhookId}/test`);
                const result = testResponse.data;
                if (result.success) {
                  message.success(`Webhook test successful (HTTP ${result.statusCode}). Approver verified!`);
                  // Verify the system approver after successful webhook test
                  try {
                    await api.post(`/approvers/${approverId}/verify-webhook`, {
                      success: true,
                      responseCode: result.statusCode,
                    });
                  } catch {
                    // Verification might auto-trigger on webhook test success
                    console.log('Auto-verification may have occurred');
                  }
                } else {
                  message.warning(result.message || 'Webhook test failed. Approver remains in draft status.');
                }
              } catch (err: any) {
                message.error(err.message || 'Failed to test webhook');
              }
              resetForm();
              onSuccess(approverId);
            },
            onCancel: () => {
              resetForm();
              onSuccess(approverId);
            },
          });
        }
      } else {
        // Person approver - check what types of channels were added
        const hasEmailChannels = validChannels.some(c => c.channelType === 'email');
        const hasSlackChannels = validChannels.some(
          c => c.channelType === 'slack_user' || c.channelType === 'slack_channel'
        );
        // Check for Teams channels (auto-verified like Slack)
        const hasTeamsChannels = validChannels.some(
          c => c.channelType === 'teams_user' || c.channelType === 'teams_channel'
        );
        const hasAutoVerifiedChannels = hasSlackChannels || hasTeamsChannels;

        // Check if approver was created as already verified
        // (happens when all email channels use company-verified emails)
        const isAlreadyVerified = response.data.status === 'verified';

        // If auto-verify is enabled (promotion wizard), skip verification modal
        if (autoVerify) {
          // Auto-verified - just close and notify parent
          resetForm();
          onSuccess(approverId);
        }
        // If already verified (email was company-verified), show success
        else if (isAlreadyVerified) {
          modal.success({
            title: 'Approver Created',
            content: (
              <div>
                <p>The approver has been created and is ready to use.</p>
                <p>Email address was already verified for your company, so no additional verification is needed.</p>
              </div>
            ),
            onOk: () => {
              resetForm();
              onSuccess(approverId);
            },
          });
        }
        // Slack and Teams channels are auto-verified, only email needs verification
        else if (hasEmailChannels) {
          // Has email channels - need to send verification
          modal.confirm({
            title: 'Send Verification Now?',
            content: (
              <div>
                <p>The approver has been created in <strong>draft</strong> status.</p>
                {hasAutoVerifiedChannels ? (
                  <p>
                    {hasSlackChannels && hasTeamsChannels ? 'Slack and Teams channels are' :
                     hasSlackChannels ? 'Slack channels are' : 'Teams channels are'} ready to use.
                    Would you like to send a verification email for the email channel?
                    The approver must verify their email before they can be assigned to policies.
                  </p>
                ) : (
                  <p>
                    Would you like to send a verification email now? The approver must verify
                    their email before they can be assigned to policies.
                  </p>
                )}
              </div>
            ),
            okText: 'Send Verification',
            cancelText: 'Later',
            onOk: async () => {
              try {
                await api.post(`/approvers/${approverId}/verify`);
                message.success('Verification email sent');
              } catch (err: any) {
                message.error(err.message || 'Failed to send verification');
              }
              resetForm();
              onSuccess(approverId);
            },
            onCancel: () => {
              resetForm();
              onSuccess(approverId);
            },
          });
        } else {
          // Only Slack/Teams channels - no verification needed, auto-verified
          modal.success({
            title: 'Approver Created',
            content: (
              <div>
                <p>The approver has been created and is ready to use.</p>
                <p>
                  {hasSlackChannels && hasTeamsChannels
                    ? 'Slack and Teams channels are automatically verified'
                    : hasSlackChannels
                    ? 'Slack channels are automatically verified'
                    : 'Teams channels are automatically verified'
                  } and can be assigned to policies immediately.
                </p>
              </div>
            ),
            onOk: () => {
              resetForm();
              onSuccess(approverId);
            },
          });
        }
      }
    } catch (error: any) {
      if (error.error === 'approver_exists') {
        message.error('An approver with this ID already exists');
      } else {
        message.error(error.message || 'Failed to add approver');
      }
      console.error('Failed to add approver:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    setChannels([{ channelType: 'email', channelId: '', isPrimary: true }]);
    // Reset approver type state (use lockedType if provided)
    setApproverType(lockedType || 'person');
    setSelectedWebhookId(null);
    // Reset environment state (use locked if provided)
    setEnvironmentId(lockedEnvironment || initialEnvironment);
    // Reset validation state
    onCancel();
  };

  const addChannel = () => {
    setChannels([...channels, { channelType: 'email', channelId: '' }]);
  };

  const removeChannel = (index: number) => {
    if (channels.length > 1) {
      const newChannels = channels.filter((_, i) => i !== index);
      // If we removed the primary channel, make the first one primary
      if (channels[index].isPrimary && newChannels.length > 0) {
        newChannels[0].isPrimary = true;
      }
      setChannels(newChannels);
    }
  };

  // Set a channel as primary
  const setPrimaryChannel = (index: number) => {
    const updated = channels.map((c, i) => ({
      ...c,
      isPrimary: i === index,
    }));
    setChannels(updated);
  };

  const updateChannel = (
    index: number,
    field: 'channelType' | 'channelId',
    value: string
  ) => {
    const updated = [...channels];
    updated[index] = { ...updated[index], [field]: value };
    setChannels(updated);
  };

  const getChannelPlaceholder = (type: ChannelType): string => {
    return (
      CHANNEL_TYPE_OPTIONS.find(opt => opt.value === type)?.placeholder || ''
    );
  };

  // Validate Slack ID
  const validateSlackChannel = async (index: number) => {
    const channel = channels[index];
    const slackId = channel.channelId.trim();

    if (!slackId) {
      message.warning('Please enter a Slack ID first');
      return;
    }

    // Client-side format validation before calling API
    const isUserType = channel.channelType === 'slack_user';
    const expectedPrefix = isUserType ? 'U' : 'C';
    const channelLabel = isUserType ? 'Slack user ID' : 'Slack channel ID';

    if (!slackId.startsWith(expectedPrefix)) {
      const updated = [...channels];
      updated[index] = {
        ...updated[index],
        slackValidation: {
          valid: false,
          error: `${channelLabel}s must start with '${expectedPrefix}' (e.g., ${expectedPrefix}0123456789)`,
        },
      };
      setChannels(updated);
      message.error(`Invalid format: ${channelLabel}s start with '${expectedPrefix}'`);
      return;
    }

    if (slackId.length < 9 || slackId.length > 15) {
      const updated = [...channels];
      updated[index] = {
        ...updated[index],
        slackValidation: {
          valid: false,
          error: `${channelLabel} should be 9-15 characters (e.g., ${expectedPrefix}0123456789)`,
        },
      };
      setChannels(updated);
      message.error(`Invalid length: ${channelLabel} should be 9-15 characters`);
      return;
    }

    // Update state to show loading
    const updated = [...channels];
    updated[index] = { ...updated[index], slackValidating: true, slackValidation: undefined };
    setChannels(updated);

    try {
      const response = await api.post('/approvers/validate-slack', {
        slackId: channel.channelId.trim(),
      });

      const result: SlackValidationResult = response.data;

      // Update state with result
      const updatedAfter = [...channels];
      updatedAfter[index] = {
        ...updatedAfter[index],
        slackValidating: false,
        slackValidation: result,
      };
      setChannels(updatedAfter);

      if (result.valid) {
        message.success(`Found: ${result.displayName} (${result.handle})`);
      } else {
        message.error(result.error || 'Invalid Slack ID');
      }
    } catch (error: any) {
      // Update state with error
      const updatedError = [...channels];
      updatedError[index] = {
        ...updatedError[index],
        slackValidating: false,
        slackValidation: {
          valid: false,
          error: error.message || 'Failed to validate Slack ID',
        },
      };
      setChannels(updatedError);
      message.error('Failed to validate Slack ID');
    }
  };

  // Check if a channel is a Slack channel type
  const isSlackChannel = (type: ChannelType): boolean => {
    return type === 'slack_user' || type === 'slack_channel';
  };

  // Check if a channel is a Teams channel type
  const isTeamsChannel = (type: ChannelType): boolean => {
    return type === 'teams_user' || type === 'teams_channel';
  };

  // Check if all Slack channels are validated
  const hasUnvalidatedSlackChannels = (): boolean => {
    return channels.some(
      c =>
        isSlackChannel(c.channelType) &&
        c.channelId.trim() !== '' &&
        (!c.slackValidation || !c.slackValidation.valid)
    );
  };

  return (
    <Modal
      open={open}
      title={
        <Space>
          <UserAddOutlined />
          Add Approver
        </Space>
      }
      onCancel={handleCancel}
      footer={
        <Space>
          <Button onClick={handleCancel}>Cancel</Button>
          <Button
            type="primary"
            loading={loading}
            onClick={() => form.submit()}
            disabled={
              // Disable based on approver type validation
              // Also check for Teams config
              approverType === 'system'
                ? !selectedWebhookId || availableWebhooks.length === 0
                : hasUnvalidatedSlackChannels() || slackNotConfigured || teamsNotConfigured
            }
          >
            Add Approver
          </Button>
        </Space>
      }
      width={650}
    >
      <Alert
        message="Approver Directory"
        description={
          approverType === 'system'
            ? "System approvers are verified via webhook test. Once verified, they can be assigned to policies."
            : "All notification channels must be verified before approvers can be assigned to policies."
        }
        type="info"
        showIcon
        icon={<InfoCircleOutlined />}
        style={{ marginBottom: '24px' }}
      />

      {/* Slack configuration error - blocks submission (only for person approvers) */}
      {approverType === 'person' && slackNotConfigured && (
        <Alert
          message="Slack Integration Required"
          description={
            <div>
              <p style={{ marginBottom: '8px' }}>
                You have added Slack channels for this approver, but your company has not configured Slack integration yet.
              </p>
              <p style={{ marginBottom: '8px' }}>
                <strong>To proceed, either:</strong>
              </p>
              <ul style={{ marginBottom: '8px', paddingLeft: '20px' }}>
                <li>
                  Configure your Slack workspace in{' '}
                  <a
                    href="/settings/company"
                    onClick={(e) => {
                      e.preventDefault();
                      // Close modal and navigate - will reopen fresh
                      onCancel();
                      window.location.href = '/settings/company';
                    }}
                    style={{ color: '#1890ff', textDecoration: 'underline' }}
                  >
                    <SettingOutlined /> Company Settings
                  </a>
                </li>
                <li>Remove the Slack channels from this approver</li>
              </ul>
            </div>
          }
          type="error"
          showIcon
          icon={<WarningOutlined />}
          style={{ marginBottom: '24px' }}
        />
      )}

      {/* Teams configuration error - blocks submission (only for person approvers) */}
      {approverType === 'person' && teamsNotConfigured && (
        <Alert
          message="Microsoft Teams Integration Required"
          description={
            <div>
              <p style={{ marginBottom: '8px' }}>
                You have added Teams channels for this approver, but your company has not configured Microsoft Teams integration yet.
              </p>
              <p style={{ marginBottom: '8px' }}>
                <strong>To proceed, either:</strong>
              </p>
              <ul style={{ marginBottom: '8px', paddingLeft: '20px' }}>
                <li>
                  Configure your Microsoft Teams tenant in{' '}
                  <a
                    href="/settings/company"
                    onClick={(e) => {
                      e.preventDefault();
                      // Close modal and navigate - will reopen fresh
                      onCancel();
                      window.location.href = '/settings/company';
                    }}
                    style={{ color: '#1890ff', textDecoration: 'underline' }}
                  >
                    <SettingOutlined /> Company Settings
                  </a>
                </li>
                <li>Remove the Teams channels from this approver</li>
              </ul>
            </div>
          }
          type="error"
          showIcon
          icon={<WarningOutlined />}
          style={{ marginBottom: '24px' }}
        />
      )}

      <Form
        form={form}
        layout="vertical"
        onFinish={handleSubmit}
      >
        <Form.Item
          label="Approver ID"
          name="approverId"
          rules={[
            { required: true, message: 'Please enter an approver ID' },
            {
              pattern: /^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$/,
              message: 'Must be lowercase alphanumeric with hyphens (e.g., john-doe, finance-team)',
            },
            { max: 50, message: 'Maximum 50 characters' },
          ]}
          extra="Unique identifier used in policies (e.g., 'john-cfo', 'finance-team')"
        >
          <Input placeholder="e.g., john-cfo" size="large" />
        </Form.Item>

        <Form.Item
          label="Display Name"
          name="displayName"
          rules={[
            { required: true, message: 'Please enter a display name' },
            { max: 100, message: 'Maximum 100 characters' },
          ]}
          extra="Human-readable name shown in the UI"
        >
          <Input placeholder="e.g., John Smith (CFO)" size="large" />
        </Form.Item>

        {/* Approver Type Selector */}
        <Form.Item
          label="Approver Type"
          extra={
            lockedType
              ? `Type locked to match staging approver (${lockedType === 'person' ? 'Person' : 'System'})`
              : approverType === 'person'
              ? 'Human approver notified via email or Slack'
              : 'External system (ServiceNow, Jira) notified via webhook'
          }
        >
          <Select
            value={approverType}
            onChange={(value: ApproverType) => {
              setApproverType(value);
              // Reset webhook selection when switching types
              if (value === 'person') {
                setSelectedWebhookId(null);
              }
            }}
            size="large"
            disabled={!!lockedType}
          >
            {APPROVER_TYPE_OPTIONS.map(opt => (
              <Select.Option key={opt.value} value={opt.value}>
                <Space>
                  {opt.icon}
                  {opt.label}
                </Space>
              </Select.Option>
            ))}
          </Select>
        </Form.Item>

        {/* Environment Selector (for person approvers) */}
        {approverType === 'person' && (
          <Form.Item
            label="Environment Scope"
            extra={
              lockedEnvironment
                ? `Environment locked to ${lockedEnvironment} (production approver for promotion)`
                : environmentId === null
                ? 'Available in all environments (staging and production)'
                : `Only available in ${environmentId} projects`
            }
          >
            <Select
              value={environmentId}
              onChange={(value: EnvironmentId) => setEnvironmentId(value)}
              size="large"
              style={{ width: '100%' }}
              disabled={!!lockedEnvironment}
            >
              {ENVIRONMENT_CREATE_OPTIONS.map(opt => (
                <Select.Option key={opt.value ?? 'all'} value={opt.value}>
                  <EnvironmentBadge environmentId={opt.value} showTooltip={false} />
                </Select.Option>
              ))}
            </Select>
          </Form.Item>
        )}

        {/* Show inherited environment for system approvers */}
        {approverType === 'system' && selectedWebhookId && (() => {
          const selectedWebhook = availableWebhooks.find(w => w.webhookId === selectedWebhookId);
          return (
            <Form.Item label="Environment Scope">
              <Alert
                message={
                  <Space>
                    <span>Inherited from Webhook:</span>
                    {selectedWebhook && <EnvironmentBadge environmentId={selectedWebhook.environmentId} />}
                  </Space>
                }
                description="System approvers inherit their environment scope from the selected webhook. Configure environment in webhook settings."
                type="info"
                showIcon
              />
            </Form.Item>
          );
        })()}

        {/* Conditional sections based on approver type */}
        {approverType === 'system' ? (
          <>
            <Divider orientation="left">Webhook Configuration</Divider>
            <Form.Item
              label="Webhook"
              required
              extra="Select the webhook that will receive approval request notifications"
            >
              {loadingWebhooks ? (
                <Spin size="small" />
              ) : availableWebhooks.length === 0 ? (
                <Alert
                  message="No Webhooks Available"
                  description={
                    <span>
                      No webhooks have been configured yet. Please{' '}
                      <a href="/projects" style={{ color: '#1890ff' }}>
                        create a webhook in a project
                      </a>{' '}
                      first.
                    </span>
                  }
                  type="warning"
                  showIcon
                />
              ) : (
                /* Show displayName in dropdown - simplified for better UX */
                <Select
                  value={selectedWebhookId}
                  onChange={setSelectedWebhookId}
                  placeholder="Select a webhook"
                  size="large"
                  style={{ width: '100%' }}
                  showSearch
                  optionLabelProp="label"
                  filterOption={(input, option) => {
                    const wh = availableWebhooks.find(w => w.webhookId === option?.value);
                    if (!wh) return false;
                    const search = input.toLowerCase();
                    return (
                      wh.displayName.toLowerCase().includes(search) ||
                      wh.url.toLowerCase().includes(search) ||
                      (wh.description?.toLowerCase().includes(search) ?? false)
                    );
                  }}
                >
                  {availableWebhooks.map(wh => {
                    const status = getWebhookStatus(wh);
                    return (
                      <Select.Option key={wh.webhookId} value={wh.webhookId} label={wh.displayName}>
                        <div>
                          <Space>
                            <Text strong>{wh.displayName}</Text>
                            <EnvironmentBadge environmentId={wh.environmentId} showTooltip={false} />
                            {status === 'error' && (
                              <Tooltip title="Circuit breaker open - webhook is failing">
                                <Tag color="red" icon={<ExclamationCircleOutlined />}>Failing</Tag>
                              </Tooltip>
                            )}
                            {status === 'inactive' && (
                              <Tooltip title="Webhook is disabled">
                                <Tag color="orange" icon={<PauseCircleOutlined />}>Disabled</Tag>
                              </Tooltip>
                            )}
                          </Space>
                          <br />
                          <Text type="secondary" style={{ fontSize: 11 }}>
                            {wh.url.length > 50 ? `${wh.url.substring(0, 50)}...` : wh.url}
                          </Text>
                        </div>
                      </Select.Option>
                    );
                  })}
                </Select>
              )}
            </Form.Item>
          </>
        ) : (
          <>
            <Divider orientation="left">Notification Channels</Divider>

            <div style={{ marginBottom: '16px' }}>
          {channels.map((channel, index) => (
            <div key={index} style={{ marginBottom: '12px' }}>
              <Space style={{ display: 'flex' }} align="start">
                <Select
                  value={channel.channelType}
                  onChange={value => {
                    // Update channel type and clear validation in one state update
                    const updated = [...channels];
                    updated[index] = {
                      ...updated[index],
                      channelType: value as ChannelType,
                      slackValidation: undefined
                    };
                    setChannels(updated);
                  }}
                  style={{ width: 160 }}
                  size="large"
                  popupMatchSelectWidth={false}
                  getPopupContainer={trigger => trigger.parentElement || document.body}
                >
                  {CHANNEL_TYPE_OPTIONS.map(opt => (
                    <Select.Option key={opt.value} value={opt.value}>
                      <Space>
                        {opt.icon}
                        {opt.label}
                      </Space>
                    </Select.Option>
                  ))}
                </Select>
                <Input
                  value={channel.channelId}
                  onChange={e => {
                    // Update channel ID and clear validation in one state update
                    const updated = [...channels];
                    updated[index] = {
                      ...updated[index],
                      channelId: e.target.value,
                      // Clear validation when ID changes for Slack channels
                      slackValidation: isSlackChannel(channel.channelType) ? undefined : updated[index].slackValidation,
                    };
                    setChannels(updated);
                  }}
                  placeholder={getChannelPlaceholder(channel.channelType)}
                  style={{ width: 240 }}
                  size="large"
                  suffix={
                    // Show validation status for Slack channels
                    isSlackChannel(channel.channelType) && channel.slackValidation ? (
                      channel.slackValidation.valid ? (
                        <Tooltip title={`${channel.slackValidation.displayName} (${channel.slackValidation.handle})`}>
                          <CheckCircleOutlined style={{ color: '#52c41a' }} />
                        </Tooltip>
                      ) : (
                        <Tooltip title={channel.slackValidation.error}>
                          <CloseCircleOutlined style={{ color: '#ff4d4f' }} />
                        </Tooltip>
                      )
                    ) : // Show verification status for email channels
                    channel.channelType === 'email' && channel.channelId.trim() ? (
                      isEmailVerified(channel.channelId) ? (
                        <Tooltip title="Already verified - no verification email will be sent">
                          <CheckCircleOutlined style={{ color: '#52c41a' }} />
                        </Tooltip>
                      ) : (
                        <Tooltip title="Verification email will be sent">
                          <MailOutlined style={{ color: '#8c8c8c' }} />
                        </Tooltip>
                      )
                    ) : undefined
                  }
                />
                {/* Verify button for Slack channels */}
                {isSlackChannel(channel.channelType) && slackConfig?.configured && (
                  <Tooltip title="Verify this Slack ID">
                    <Button
                      icon={channel.slackValidating ? <Spin size="small" /> : <SearchOutlined />}
                      onClick={() => validateSlackChannel(index)}
                      disabled={channel.slackValidating || !channel.channelId.trim()}
                      size="large"
                    >
                      Verify
                    </Button>
                  </Tooltip>
                )}
                {/* Primary channel selector */}
                {channels.length > 1 && (
                  <Tooltip title={channel.isPrimary ? 'Primary channel (notified first)' : 'Set as primary channel'}>
                    <Button
                      type="text"
                      icon={channel.isPrimary ? <StarFilled style={{ color: '#faad14' }} /> : <StarOutlined />}
                      onClick={() => setPrimaryChannel(index)}
                    />
                  </Tooltip>
                )}
                <Button
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() => removeChannel(index)}
                  disabled={channels.length === 1}
                />
              </Space>
              {/* Show validation result below the input */}
              {isSlackChannel(channel.channelType) && channel.slackValidation && (
                <div style={{ marginLeft: 160, paddingLeft: 8, marginTop: 4 }}>
                  {channel.slackValidation.valid ? (
                    <Text type="success" style={{ fontSize: 12 }}>
                      <CheckCircleOutlined /> {channel.slackValidation.displayName} ({channel.slackValidation.handle})
                    </Text>
                  ) : (
                    <Text type="danger" style={{ fontSize: 12 }}>
                      <CloseCircleOutlined /> {channel.slackValidation.error}
                    </Text>
                  )}
                </div>
              )}
            </div>
          ))}
          <Button
            type="dashed"
            onClick={addChannel}
            icon={<PlusOutlined />}
            style={{ width: '100%' }}
          >
            Add Another Channel
          </Button>
            </div>
          </>
        )}

        <Form.Item
          label="Notes (Optional)"
          name="notes"
          rules={[{ max: 500, message: 'Maximum 500 characters' }]}
        >
          <TextArea
            rows={2}
            placeholder="e.g., Primary approver for high-value transactions"
            showCount
            maxLength={500}
          />
        </Form.Item>
      </Form>

      <Divider />

      <Space direction="vertical" size="small" style={{ width: '100%' }}>
        <Text strong>What happens next?</Text>
        {approverType === 'system' ? (
          <ul style={{ paddingLeft: '20px', marginBottom: 0 }}>
            <li>
              <Text type="secondary"><strong>Webhook</strong>: Use "Test Webhook" button to verify the webhook can receive notifications</Text>
            </li>
            <li>
              <Text type="secondary"><strong>Verification</strong>: System approvers are verified when webhook test succeeds</Text>
            </li>
            <li>
              <Text type="secondary"><strong>Notifications</strong>: When assigned to a policy, approval requests are sent to the webhook URL</Text>
            </li>
          </ul>
        ) : (
          <ul style={{ paddingLeft: '20px', marginBottom: 0 }}>
            <li>
              <Text type="secondary"><strong>Slack</strong>: Click "Verify" to validate each Slack ID before adding</Text>
            </li>
            <li>
              <Text type="secondary"><strong>Teams</strong>: Channels are auto-verified when your tenant is configured</Text>
            </li>
            <li>
              <Text type="secondary"><strong>Email</strong>: Use "Send Verification" after adding to verify the address</Text>
            </li>
            <li>
              <Text type="secondary"><strong>Primary</strong>: Click <StarFilled style={{ color: '#faad14', fontSize: 12 }} /> to set which channel is notified first (fallback to others if delivery fails)</Text>
            </li>
          </ul>
        )}
      </Space>
    </Modal>
  );
}
