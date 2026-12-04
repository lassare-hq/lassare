/**
 * Edit Approver Modal
 *
 * Modal for editing an existing approver's details and channels.
 *
 * Features:
 * - Edit display name and notes
 * - Add/remove notification channels (person approvers)
 * - Webhook selector (system approvers)
 * - Slack ID validation for new channels
 * - Microsoft Teams channel support
 * - Warning about re-verification when channels change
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
  EditOutlined,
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
  ExclamationCircleOutlined,
  StarOutlined,
  StarFilled,
  ApiOutlined,
  PauseCircleOutlined,
} from '@ant-design/icons';
import TeamsIcon from '@/components/icons/TeamsIcon';  // Microsoft Teams icon
import api from '@/services/api-client';
import type { Approver, ChannelType, ApproverChannel } from '@/types/approver';
import EnvironmentBadge from '@/components/EnvironmentBadge';

// Webhook interface for system approvers
interface Webhook {
  webhookId: string;
  displayName: string;
  description?: string;
  url: string;
  enabled: boolean;
  circuitBreakerOpen?: boolean;
  environmentId?: string | null;
}

// Helper to get webhook status for display
const getWebhookStatus = (webhook: Webhook): 'active' | 'inactive' | 'error' => {
  if (webhook.circuitBreakerOpen) return 'error';
  return webhook.enabled ? 'active' : 'inactive';
};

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

interface EditApproverModalProps {
  open: boolean;
  approver: Approver | null;
  onCancel: () => void;
  onSuccess: () => void;
}

interface ChannelInput {
  channelType: ChannelType;
  channelId: string;
  isExisting?: boolean;  // Track if this was an existing channel
  existingStatus?: string;  // Original status if existing
  slackValidation?: SlackValidationResult;
  slackValidating?: boolean;
  // Primary channel designation
  isPrimary?: boolean;
}

interface ApproverFormData {
  displayName: string;
  notes?: string;
}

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

export default function EditApproverModal({
  open,
  approver,
  onCancel,
  onSuccess,
}: EditApproverModalProps): React.JSX.Element {
  const { message, modal } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [channels, setChannels] = useState<ChannelInput[]>([]);
  const [originalChannels, setOriginalChannels] = useState<string>('');
  const [originalChannelIdentity, setOriginalChannelIdentity] = useState<string>('');

  // Track company Slack configuration
  const [slackConfig, setSlackConfig] = useState<SlackConfig | null>(null);
  const [loadingSlackConfig, setLoadingSlackConfig] = useState(false);

  // Track company Teams configuration
  const [teamsConfig, setTeamsConfig] = useState<TeamsConfig | null>(null);
  const [loadingTeamsConfig, setLoadingTeamsConfig] = useState(false);

  // System approver webhook state
  const [selectedWebhookId, setSelectedWebhookId] = useState<string | null>(null);
  const [originalWebhookId, setOriginalWebhookId] = useState<string | null>(null);
  const [availableWebhooks, setAvailableWebhooks] = useState<Webhook[]>([]);
  const [loadingWebhooks, setLoadingWebhooks] = useState(false);

  // Initialize form when approver changes
  useEffect(() => {
    if (open && approver) {
      form.setFieldsValue({
        displayName: approver.displayName,
        notes: approver.notes || '',
      });

      // Handle system approvers differently
      if (approver.approverType === 'system') {
        setSelectedWebhookId(approver.webhookId || null);
        setOriginalWebhookId(approver.webhookId || null);
        fetchWebhooks();
      } else {
        // Convert existing channels to ChannelInput format (person approvers)
        const existingChannels: ChannelInput[] = approver.channels.map((ch: ApproverChannel, index: number) => ({
          channelType: ch.channelType,
          channelId: ch.channelId,
          isExisting: true,
          existingStatus: ch.status,
          // Pre-validate Slack channels that already exist
          slackValidation: (ch.channelType === 'slack_user' || ch.channelType === 'slack_channel')
            ? {
                valid: true,
                displayName: ch.slackDisplayName,
                handle: ch.slackHandle,
              }
            : undefined,
          // Load isPrimary flag (default first channel if none marked)
          isPrimary: ch.isPrimary ?? (index === 0),
        }));

        setChannels(existingChannels.length > 0 ? existingChannels : [{ channelType: 'email', channelId: '', isPrimary: true }]);
        // Include isPrimary in original snapshot for change detection
        setOriginalChannels(JSON.stringify(existingChannels.map(c => ({ type: c.channelType, id: c.channelId, isPrimary: c.isPrimary || false }))));
        // Store identity separately (without isPrimary) for re-verification check
        setOriginalChannelIdentity(JSON.stringify(existingChannels.map(c => ({ type: c.channelType, id: c.channelId }))));

        fetchSlackConfig();
        fetchTeamsConfig();  // Also fetch Teams config
      }
    }
  }, [open, approver, form]);

  // Fetch available webhooks for system approvers
  const fetchWebhooks = async () => {
    setLoadingWebhooks(true);
    try {
      const response = await api.get('/webhooks');
      setAvailableWebhooks(response.data.webhooks || []);
    } catch (error) {
      setAvailableWebhooks([]);
    } finally {
      setLoadingWebhooks(false);
    }
  };

  const fetchSlackConfig = async () => {
    setLoadingSlackConfig(true);
    try {
      const response = await api.get('/companies/me/slack');
      setSlackConfig(response.data);
    } catch (error) {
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
      setTeamsConfig({ tenantId: null, tenantName: null, configured: false, appInstalled: false });
    } finally {
      setLoadingTeamsConfig(false);
    }
  };

  // Check if channels have been modified (including isPrimary changes)
  const channelsModified = (): boolean => {
    const currentChannels = JSON.stringify(
      channels
        .filter(c => c.channelId.trim() !== '')
        .map(c => ({ type: c.channelType, id: c.channelId, isPrimary: c.isPrimary || false }))
    );
    return currentChannels !== originalChannels;
  };

  // Check if channel IDENTITY changed (type/id) - this requires re-verification
  // isPrimary changes do NOT require re-verification
  const channelIdentityChanged = (): boolean => {
    const currentIdentity = JSON.stringify(
      channels
        .filter(c => c.channelId.trim() !== '')
        .map(c => ({ type: c.channelType, id: c.channelId }))
    );
    return currentIdentity !== originalChannelIdentity;
  };

  // Check if NEW email channels are being added (not just removing/reordering)
  const hasNewEmailChannels = (): boolean => {
    // Parse original channel identities
    const originalSet = new Set<string>();
    try {
      const original = JSON.parse(originalChannelIdentity) as { type: string; id: string }[];
      original.forEach(c => originalSet.add(`${c.type}:${c.id}`));
    } catch {
      return false;
    }
    // Check if any current email channels are new
    return channels.some(
      c => c.channelType === 'email' && c.channelId.trim() !== '' && !originalSet.has(`email:${c.channelId}`)
    );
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
    if (!approver) return;

    // Handle system approvers differently
    if (approver.approverType === 'system') {
      // System approver validation
      if (!selectedWebhookId) {
        message.error('Please select a webhook for this system approver');
        return;
      }
      await performUpdate(values, []);
      return;
    }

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
        'Please configure Slack integration in Company Settings before adding Slack channels.'
      );
      return;
    }

    // Block submission if Teams channels without Teams config
    const hasTeamsInValidChannels = validChannels.some(
      c => c.channelType === 'teams_user' || c.channelType === 'teams_channel'
    );
    if (hasTeamsInValidChannels && !teamsConfig?.configured) {
      message.error(
        'Please configure Microsoft Teams integration in Company Settings before adding Teams channels.'
      );
      return;
    }

    // Block submission if new Slack channels aren't validated
    if (hasUnvalidatedSlackChannels()) {
      message.error(
        'Please validate all new Slack IDs before saving. Click the "Verify" button next to each Slack channel.'
      );
      return;
    }

    // Show warning only if adding NEW email channels to a verified approver
    // Removing channels or adding Slack (auto-verified) doesn't need warning
    if (hasNewEmailChannels() && approver.status === 'verified') {
      modal.confirm({
        title: 'Adding New Email Channel',
        icon: <ExclamationCircleOutlined />,
        content: (
          <div>
            <p>
              You are adding a new email channel to a verified approver.
            </p>
            <p>
              <strong>Note:</strong> The new email may require verification if not already
              verified at the company level.
            </p>
          </div>
        ),
        okText: 'Continue',
        cancelText: 'Cancel',
        onOk: () => performUpdate(values, validChannels),
      });
    } else {
      await performUpdate(values, validChannels);
    }
  };

  const performUpdate = async (values: ApproverFormData, validChannels: ChannelInput[]) => {
    if (!approver) return;

    setLoading(true);
    try {
      // Build request based on approver type
      const requestBody: Record<string, any> = {
        displayName: values.displayName,
        notes: values.notes,
      };

      if (approver.approverType === 'system') {
        // System approver - update webhook if changed
        if (selectedWebhookId !== originalWebhookId) {
          requestBody.webhookId = selectedWebhookId;
        }
      } else {
        // Person approver - transform channels to API format
        const apiChannels = validChannels.map(c => {
          const base: Record<string, string | boolean> = { type: c.channelType };
          if (c.channelType === 'email') {
            base.email = c.channelId;
          } else if (c.channelType === 'slack_user') {
            base.slackUserId = c.channelId;
            if (slackConfig?.workspaceId) {
              base.slackWorkspaceId = slackConfig.workspaceId;
            }
          } else if (c.channelType === 'slack_channel') {
            base.slackChannelId = c.channelId;
            if (slackConfig?.workspaceId) {
              base.slackWorkspaceId = slackConfig.workspaceId;
            }
          }
          // Microsoft Teams channels
          else if (c.channelType === 'teams_user') {
            base.teamsUserId = c.channelId;
            if (teamsConfig?.tenantId) {
              base.teamsTenantId = teamsConfig.tenantId;
            }
          } else if (c.channelType === 'teams_channel') {
            base.teamsChannelId = c.channelId;
            if (teamsConfig?.tenantId) {
              base.teamsTenantId = teamsConfig.tenantId;
            }
          }
          // Include primary channel flag
          if (c.isPrimary) {
            base.isPrimary = true;
          }
          return base;
        });

        if (channelsModified()) {
          requestBody.channels = apiChannels;
        }
      }

      await api.put(`/approvers/${approver.approverId}`, requestBody);

      message.success('Approver updated successfully');
      onSuccess();
    } catch (error: any) {
      message.error(error.message || 'Failed to update approver');
      console.error('Failed to update approver:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    setChannels([]);
    setSelectedWebhookId(null);
    setOriginalWebhookId(null);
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

    // Client-side format validation
    const isUserType = channel.channelType === 'slack_user';
    const expectedPrefix = isUserType ? 'U' : 'C';
    const channelLabel = isUserType ? 'Slack user ID' : 'Slack channel ID';

    if (!slackId.startsWith(expectedPrefix)) {
      const updated = [...channels];
      updated[index] = {
        ...updated[index],
        slackValidation: {
          valid: false,
          error: `${channelLabel}s must start with '${expectedPrefix}'`,
        },
      };
      setChannels(updated);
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

  const isSlackChannel = (type: ChannelType): boolean => {
    return type === 'slack_user' || type === 'slack_channel';
  };

  // Check if a channel is a Teams channel type
  const isTeamsChannel = (type: ChannelType): boolean => {
    return type === 'teams_user' || type === 'teams_channel';
  };

  // Check if new (non-existing) Slack channels need validation
  const hasUnvalidatedSlackChannels = (): boolean => {
    return channels.some(
      c =>
        isSlackChannel(c.channelType) &&
        c.channelId.trim() !== '' &&
        !c.isExisting &&  // Only check new channels
        (!c.slackValidation || !c.slackValidation.valid)
    );
  };

  if (!approver) {
    return <></>;
  }

  return (
    <Modal
      open={open}
      title={
        <Space>
          <EditOutlined />
          Edit Approver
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
              // Also check for Teams config
              approver?.approverType === 'system'
                ? !selectedWebhookId
                : hasUnvalidatedSlackChannels() || slackNotConfigured || teamsNotConfigured
            }
          >
            Save Changes
          </Button>
        </Space>
      }
      width={650}
    >
      <Alert
        message={`Editing: ${approver.approverId}`}
        description={
          hasNewEmailChannels() && approver.status === 'verified'
            ? 'New email channels may require verification if not already verified.'
            : 'Update approver details and notification channels.'
        }
        type={hasNewEmailChannels() && approver.status === 'verified' ? 'warning' : 'info'}
        showIcon
        icon={hasNewEmailChannels() && approver.status === 'verified' ? <WarningOutlined /> : <InfoCircleOutlined />}
        style={{ marginBottom: '24px' }}
      />

      {/* Slack configuration error */}
      {slackNotConfigured && (
        <Alert
          message="Slack Integration Required"
          description={
            <div>
              <p style={{ marginBottom: '8px' }}>
                You have Slack channels configured, but your company Slack integration is not set up.
              </p>
              <p>
                <a
                  href="/settings/company"
                  onClick={(e) => {
                    e.preventDefault();
                    onCancel();
                    window.location.href = '/settings/company';
                  }}
                  style={{ color: '#1890ff' }}
                >
                  <SettingOutlined /> Configure Slack in Company Settings
                </a>
              </p>
            </div>
          }
          type="error"
          showIcon
          icon={<WarningOutlined />}
          style={{ marginBottom: '24px' }}
        />
      )}

      {/* Teams configuration error */}
      {teamsNotConfigured && (
        <Alert
          message="Microsoft Teams Integration Required"
          description={
            <div>
              <p style={{ marginBottom: '8px' }}>
                You have Teams channels configured, but your company Microsoft Teams integration is not set up.
              </p>
              <p>
                <a
                  href="/settings/company"
                  onClick={(e) => {
                    e.preventDefault();
                    onCancel();
                    window.location.href = '/settings/company';
                  }}
                  style={{ color: '#1890ff' }}
                >
                  <SettingOutlined /> Configure Microsoft Teams in Company Settings
                </a>
              </p>
            </div>
          }
          type="error"
          showIcon
          icon={<WarningOutlined />}
          style={{ marginBottom: '24px' }}
        />
      )}

      {/* Environment scope (read-only) */}
      <Alert
        message={
          <Space>
            <span>Environment:</span>
            <EnvironmentBadge environmentId={approver.environmentId} />
          </Space>
        }
        description="Environment scope cannot be changed after creation. Create a new approver if you need a different environment."
        type="info"
        showIcon
        style={{ marginBottom: '24px' }}
      />

      <Form
        form={form}
        layout="vertical"
        onFinish={handleSubmit}
      >
        <Form.Item label="Approver ID">
          <Input value={approver.approverId} disabled />
        </Form.Item>

        <Form.Item
          label="Display Name"
          name="displayName"
          rules={[
            { required: true, message: 'Please enter a display name' },
            { max: 100, message: 'Maximum 100 characters' },
          ]}
        >
          <Input placeholder="e.g., John Smith (CFO)" size="large" />
        </Form.Item>

        {/* Show different content based on approver type */}
        {approver.approverType === 'system' ? (
          <>
            <Divider orientation="left">
              <Space>
                <ApiOutlined />
                Webhook Configuration
              </Space>
            </Divider>
            <div style={{ marginBottom: '16px' }}>
              <Text type="secondary" style={{ display: 'block', marginBottom: 8 }}>
                System approvers send notifications to webhooks instead of email/Slack.
              </Text>
              {loadingWebhooks ? (
                <Spin />
              ) : (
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
                    return wh.displayName.toLowerCase().includes(search) || wh.url.toLowerCase().includes(search);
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
              {selectedWebhookId !== originalWebhookId && originalWebhookId && (
                <Alert
                  message="Changing the webhook will reset verification status"
                  type="warning"
                  showIcon
                  style={{ marginTop: 8 }}
                />
              )}
            </div>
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
                        const updated = [...channels];
                        updated[index] = {
                          ...updated[index],
                          channelType: value as ChannelType,
                          isExisting: false,  // Changed type = new channel
                          slackValidation: undefined,
                        };
                        setChannels(updated);
                      }}
                      style={{ width: 160 }}
                      size="large"
                      popupMatchSelectWidth={false}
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
                        const updated = [...channels];
                        const isNewValue = e.target.value !== (approver.channels.find(
                          c => c.channelType === channel.channelType
                        )?.channelId || '');
                        updated[index] = {
                          ...updated[index],
                          channelId: e.target.value,
                          isExisting: !isNewValue && channel.isExisting,
                          slackValidation: isSlackChannel(channel.channelType) && isNewValue
                            ? undefined
                            : updated[index].slackValidation,
                        };
                        setChannels(updated);
                      }}
                      placeholder={getChannelPlaceholder(channel.channelType)}
                      style={{ width: 240 }}
                      size="large"
                      suffix={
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
                        ) : undefined
                      }
                    />
                    {/* Verify button for new Slack channels */}
                    {isSlackChannel(channel.channelType) && !channel.isExisting && slackConfig?.configured && (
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
                  {/* Show validation result */}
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
                  {/* Show existing channel status */}
                  {channel.isExisting && channel.existingStatus && (
                    <div style={{ marginLeft: 160, paddingLeft: 8, marginTop: 4 }}>
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        Status: {channel.existingStatus.replace('_', ' ')}
                      </Text>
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
    </Modal>
  );
}
