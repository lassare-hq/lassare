'use client';

/**
 * Notification Settings Page
 *
 * Allows users to manage their notification preferences:
 * - Delivery channel preference (email, slack, or both)
 * - Slack channel selection (OAuth-based) or webhook URL (legacy)
 * - What notifications to receive (team activity, security alerts, webhook failures)
 * - Digest frequency (off, daily, weekly)
 * - Quiet hours configuration
 *
 * Added references to Policies and Approvers for approval-related notifications
 * Added OAuth-based Slack with channel picker, fallback to webhook URL
 */

import React, { useEffect, useState, useCallback, useRef } from 'react';
import Link from 'next/link';
import {
  Card,
  Form,
  Switch,
  Input,
  Select,
  Button,
  Space,
  Typography,
  Divider,
  Spin,
  Alert,
  Tooltip,
  Empty,
  Radio,
  App,
} from 'antd';
import {
  BellOutlined,
  MailOutlined,
  SlackOutlined,
  ClockCircleOutlined,
  ThunderboltOutlined,
  FileProtectOutlined,
  TeamOutlined,
  SettingOutlined,
  InfoCircleOutlined,
  ReloadOutlined,
  CheckOutlined,
  SendOutlined,
} from '@ant-design/icons';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;
const { Option } = Select;

interface SlackChannel {
  channelId: string;
  name: string;
  isPrivate: boolean;
  isMember: boolean;
}

interface SlackStatus {
  connected: boolean;
  workspaceId: string | null;
  workspaceName: string | null;
  channels: SlackChannel[];
  canDm: boolean;
}

interface SlackSettings {
  enabled: boolean;
  channelId: string | null;
  channelName: string | null;
  useDm: boolean;
  webhookUrl: string | null; // Legacy fallback
}

interface EmailSettings {
  teamActivity: boolean;
  securityAlertLevel: 'critical' | 'all';
  webhookFailures: boolean;
}

interface NotificationPreferences {
  email: EmailSettings;
  slack: SlackSettings;
  preferredChannel: 'email' | 'slack' | 'both';
  digestFrequency: 'off' | 'daily' | 'weekly';
}

const defaultPreferences: NotificationPreferences = {
  email: {
    teamActivity: true,
    securityAlertLevel: 'critical',
    webhookFailures: true,
  },
  slack: {
    enabled: false,
    channelId: null,
    channelName: null,
    useDm: false,
    webhookUrl: null,
  },
  preferredChannel: 'email',
  digestFrequency: 'off',
};

export default function NotificationsSettingsPage() {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [preferences, setPreferences] = useState<NotificationPreferences>(defaultPreferences);
  const [testingSlack, setTestingSlack] = useState(false);

  // Slack OAuth status
  const [slackStatus, setSlackStatus] = useState<SlackStatus>({
    connected: false,
    workspaceId: null,
    workspaceName: null,
    channels: [],
    canDm: false,
  });
  const [loadingSlackChannels, setLoadingSlackChannels] = useState(false);
  const [autoSaveStatus, setAutoSaveStatus] = useState<'idle' | 'saving' | 'saved'>('idle');
  const saveTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Fetch Slack channels if connected
  const fetchSlackChannels = useCallback(async () => {
    setLoadingSlackChannels(true);
    try {
      const response = await api.get<SlackStatus>('/settings/slack/channels');
      setSlackStatus(response.data);
    } catch (error) {
      console.error('Failed to fetch Slack channels:', error);
      setSlackStatus({
        connected: false,
        workspaceId: null,
        workspaceName: null,
        channels: [],
        canDm: false,
      });
    } finally {
      setLoadingSlackChannels(false);
    }
  }, []);

  useEffect(() => {
    fetchNotificationPreferences();
    fetchSlackChannels();
  }, [fetchSlackChannels]);

  const fetchNotificationPreferences = async () => {
    setLoading(true);
    try {
      const response = await api.get<{ preferences: NotificationPreferences }>('/settings/notifications');
      const data = response.data.preferences || defaultPreferences;

      setPreferences(data);

      // Set form values - handle both old and new data formats
      const emailPrefs = data.email || {};
      const slackPrefs = data.slack || {};

      // Determine preferred channel
      let preferredChannel = data.preferredChannel || 'email';
      if (slackPrefs.enabled && preferredChannel === 'email') {
        preferredChannel = 'both';
      }

      form.setFieldsValue({
        // Channel preference
        preferredChannel: preferredChannel,
        // Slack settings (handle both camelCase and snake_case from backend)
        slackChannelId: slackPrefs.channelId || (slackPrefs as any).channel_id || '',
        slackUseDm: slackPrefs.useDm || (slackPrefs as any).use_dm || false,
        slackWebhookUrl: slackPrefs.webhookUrl || (slackPrefs as any).webhook_url || '',
        // What to receive
        teamActivity: emailPrefs.teamActivity ?? true,
        securityAlertLevel: emailPrefs.securityAlertLevel ?? 'critical',
        webhookFailures: emailPrefs.webhookFailures ?? true,
        // Digest frequency
        digestFrequency: (data.digestFrequency as string) === 'realtime' ? 'off' : (data.digestFrequency || 'off'),
      });
    } catch (error) {
      console.error('Failed to fetch notification preferences:', error);
      // Use defaults if fetch fails
      form.setFieldsValue({
        preferredChannel: 'email',
        slackChannelId: '',
        slackUseDm: false,
        slackWebhookUrl: '',
        teamActivity: true,
        securityAlertLevel: 'critical',
        webhookFailures: true,
        digestFrequency: 'off',
      });
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async (values: any) => {
    // Validate Slack settings if using Slack
    const useSlack = values.preferredChannel === 'slack' || values.preferredChannel === 'both';
    if (useSlack) {
      const hasOAuthChannel = slackStatus.connected && values.slackChannelId;
      const hasWebhook = values.slackWebhookUrl;
      if (!hasOAuthChannel && !hasWebhook) {
        message.error('Please select a Slack channel or enter a webhook URL');
        return;
      }
    }

    setSaving(true);
    setAutoSaveStatus('saving');
    try {
      // Find channel name for display
      const selectedChannel = slackStatus.channels.find(c => c.channelId === values.slackChannelId);

      const payload = {
        preferredChannel: values.preferredChannel,
        email: {
          teamActivity: values.teamActivity,
          securityAlertLevel: values.securityAlertLevel,
          webhookFailures: values.webhookFailures,
        },
        slack: {
          enabled: useSlack,
          channelId: values.slackChannelId || null,
          channelName: selectedChannel?.name || null,
          useDm: values.slackUseDm || false,
          webhookUrl: values.slackWebhookUrl || null,
        },
        digestFrequency: values.digestFrequency,
      };

      await api.put('/settings/notifications', payload);
      setAutoSaveStatus('saved');
      // Reset to idle after 2 seconds
      setTimeout(() => setAutoSaveStatus('idle'), 2000);
    } catch (error: any) {
      console.error('Failed to save notification preferences:', error);
      message.error(error.response?.data?.message || 'Failed to save notification preferences');
      setAutoSaveStatus('idle');
    } finally {
      setSaving(false);
    }
  };

  const handleTestSlack = async () => {
    const channelId = form.getFieldValue('slackChannelId');
    const webhookUrl = form.getFieldValue('slackWebhookUrl');

    // If OAuth connected and channel selected, test via OAuth endpoint
    if (slackStatus.connected && channelId) {
      setTestingSlack(true);
      try {
        await api.post('/settings/notifications/test-slack-oauth', { channelId });
        message.success('Test message sent! Check your Slack channel.');
      } catch (error: any) {
        console.error('Failed to send OAuth Slack test:', error);
        message.error(error.response?.data?.detail || 'Failed to send test message to Slack');
      } finally {
        setTestingSlack(false);
      }
      return;
    }

    // Fall back to webhook test
    if (!webhookUrl) {
      message.error('Please select a channel or enter a webhook URL first');
      return;
    }

    setTestingSlack(true);
    try {
      await api.post('/settings/notifications/test-slack', { webhookUrl });
      message.success('Test message sent! Check your Slack channel.');
    } catch (error: any) {
      console.error('Failed to send Slack test:', error);
      message.error(error.response?.data?.detail || 'Failed to send test message to Slack');
    } finally {
      setTestingSlack(false);
    }
  };

  // Debounced auto-save on form value changes
  const handleValuesChange = useCallback(() => {
    // Clear existing timeout
    if (saveTimeoutRef.current) {
      clearTimeout(saveTimeoutRef.current);
    }

    setAutoSaveStatus('idle');

    // Set new timeout for auto-save (1.5 seconds after last change)
    saveTimeoutRef.current = setTimeout(() => {
      form.submit();
    }, 1500);
  }, [form]);

  // Cleanup timeout on unmount
  useEffect(() => {
    return () => {
      if (saveTimeoutRef.current) {
        clearTimeout(saveTimeoutRef.current);
      }
    };
  }, []);

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <BellOutlined /> Notification Settings
          </Title>
          <Text type="secondary">
            Manage how and when you receive notifications
          </Text>
        </div>
        {/* Save button + Auto-save indicator */}
        <Space>
          {autoSaveStatus === 'saving' && (
            <Text type="secondary"><Spin size="small" /> Saving...</Text>
          )}
          {autoSaveStatus === 'saved' && (
            <Text style={{ color: '#52c41a' }}><CheckOutlined /> Saved</Text>
          )}
          <Button
            type="primary"
            onClick={() => form.submit()}
            loading={saving}
            size="large"
            style={{ minWidth: 100 }}
          >
            Save
          </Button>
        </Space>
      </div>

      {loading ? (
        <Card>
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
          </div>
        </Card>
      ) : (
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSave}
          onValuesChange={handleValuesChange}
          disabled={saving}
        >
          {/* Delivery Channel */}
          <Card
            title={
              <Space>
                <SendOutlined />
                <span>Delivery Channel</span>
              </Space>
            }
            style={{ marginBottom: 16 }}
          >
            <Alert
              message="In-app notifications are always enabled"
              description="You'll always see notifications in the bell icon above, regardless of your email/Slack settings."
              type="info"
              showIcon
              icon={<BellOutlined />}
              style={{ marginBottom: 24 }}
            />

            <Paragraph type="secondary" style={{ marginBottom: 16 }}>
              Choose how you want to receive alert notifications (team activity, security, webhook failures).
            </Paragraph>

            <Form.Item name="preferredChannel" style={{ marginBottom: 16 }}>
              <Radio.Group>
                <Space direction="vertical">
                  <Radio value="email">
                    <MailOutlined style={{ marginRight: 8 }} />
                    <Text strong>Email only</Text>
                    <Text type="secondary" style={{ marginLeft: 8 }}>Standard email notifications</Text>
                  </Radio>
                  <Radio value="slack">
                    <SlackOutlined style={{ marginRight: 8 }} />
                    <Text strong>Slack only</Text>
                    <Text type="secondary" style={{ marginLeft: 8 }}>Real-time Slack messages</Text>
                  </Radio>
                  <Radio value="both">
                    <Space>
                      <MailOutlined />
                      <span>+</span>
                      <SlackOutlined />
                    </Space>
                    <Text strong style={{ marginLeft: 8 }}>Both</Text>
                    <Text type="secondary" style={{ marginLeft: 8 }}>Email and Slack notifications</Text>
                  </Radio>
                </Space>
              </Radio.Group>
            </Form.Item>

            {/* Slack settings - shown when slack or both selected */}
            <Form.Item
              noStyle
              shouldUpdate={(prevValues, currentValues) =>
                prevValues.preferredChannel !== currentValues.preferredChannel
              }
            >
              {({ getFieldValue }) =>
                getFieldValue('preferredChannel') === 'slack' || getFieldValue('preferredChannel') === 'both' ? (
                  <div style={{ marginTop: 16, padding: 16, background: '#fafafa', borderRadius: 8 }}>
                    {/* OAuth-based Slack (if connected) */}
                    {slackStatus.connected ? (
                      <>
                        <Alert
                          message={
                            <Space>
                              <SlackOutlined />
                              <span>Connected to <strong>{slackStatus.workspaceName || 'Slack'}</strong></span>
                            </Space>
                          }
                          type="success"
                          showIcon={false}
                          style={{ marginBottom: 16 }}
                        />

                        <Form.Item
                          label={
                            <Space>
                              <span>Send notifications to</span>
                              <Tooltip title="Refresh channel list">
                                <Button
                                  type="text"
                                  size="small"
                                  icon={<ReloadOutlined spin={loadingSlackChannels} />}
                                  onClick={fetchSlackChannels}
                                  disabled={loadingSlackChannels}
                                />
                              </Tooltip>
                            </Space>
                          }
                          name="slackChannelId"
                          rules={[{ required: true, message: 'Please select a channel' }]}
                          extra={
                            slackStatus.channels.length === 0 ? (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                No channels found. Invite the Lassare app to a channel in Slack by typing <Text code>/invite @Lassare</Text> then click refresh.
                              </Text>
                            ) : (
                              <Text type="secondary" style={{ fontSize: 12 }}>
                                Only channels where Lassare is invited are shown. To add more, type <Text code>/invite @Lassare</Text> in any Slack channel.
                              </Text>
                            )
                          }
                        >
                          <Select
                            placeholder={slackStatus.channels.length === 0 ? "No channels available - invite the bot first" : "Select a channel..."}
                            size="large"
                            loading={loadingSlackChannels}
                            showSearch
                            optionFilterProp="children"
                            notFoundContent={
                              <Empty
                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                description="Invite Lassare to a Slack channel first"
                              />
                            }
                          >
                            {slackStatus.channels.map(channel => (
                              <Option key={channel.channelId} value={channel.channelId}>
                                #{channel.name} {channel.isPrivate && '🔒'}
                              </Option>
                            ))}
                          </Select>
                        </Form.Item>

                        <Button
                          icon={<ThunderboltOutlined />}
                          onClick={handleTestSlack}
                          loading={testingSlack}
                          disabled={slackStatus.channels.length === 0}
                        >
                          Send Test Message
                        </Button>
                      </>
                    ) : (
                      <>
                        {/* Not connected - show options */}
                        <Alert
                          message="Slack not connected"
                          description={
                            <div>
                              <Paragraph style={{ margin: 0 }}>
                                To use Slack notifications with channel selection, ask your admin to connect Slack in Company Settings.
                              </Paragraph>
                              <Link href="/settings/company">
                                <Button type="link" icon={<SettingOutlined />} style={{ padding: 0, marginTop: 8 }}>
                                  Go to Company Settings
                                </Button>
                              </Link>
                            </div>
                          }
                          type="warning"
                          showIcon
                          style={{ marginBottom: 16 }}
                        />

                        <Divider plain>Or use a webhook URL</Divider>

                        <Form.Item
                          label={
                            <Space>
                              <SlackOutlined />
                              <span>Slack Webhook URL</span>
                              <Tooltip title="Create an incoming webhook in your Slack workspace settings">
                                <InfoCircleOutlined style={{ color: '#8c8c8c' }} />
                              </Tooltip>
                            </Space>
                          }
                          name="slackWebhookUrl"
                          extra={
                            <Text type="secondary" style={{ fontSize: 12 }}>
                              Get a webhook URL from{' '}
                              <a href="https://api.slack.com/apps" target="_blank" rel="noopener noreferrer">
                                api.slack.com/apps
                              </a>
                              {' '}→ Incoming Webhooks
                            </Text>
                          }
                        >
                          <Input
                            placeholder="https://hooks.slack.com/services/T.../B.../xxx..."
                            size="large"
                          />
                        </Form.Item>

                        <Button
                          icon={<ThunderboltOutlined />}
                          onClick={handleTestSlack}
                          loading={testingSlack}
                          disabled={!form.getFieldValue('slackWebhookUrl')}
                        >
                          Send Test Message
                        </Button>
                      </>
                    )}
                  </div>
                ) : null
              }
            </Form.Item>
          </Card>

          {/* Alert Types */}
          <Card
            title={
              <Space>
                <BellOutlined />
                <span>Alert Types</span>
              </Space>
            }
            style={{ marginBottom: 16 }}
          >
            <Paragraph type="secondary" style={{ marginBottom: 24 }}>
              Choose which alerts you want to receive. Personal security emails (password changes, MFA updates) are always sent.
            </Paragraph>

            {/* Team Activity - Admin only */}
            <div style={{ display: 'flex', alignItems: 'flex-start', marginBottom: 20 }}>
              <Form.Item name="teamActivity" valuePropName="checked" noStyle>
                <Switch />
              </Form.Item>
              <div style={{ marginLeft: 12 }}>
                <Text strong>Team Activity</Text>
                <Text type="secondary" style={{ marginLeft: 8, fontSize: '11px' }}>Admin only</Text>
                <br />
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  Get notified when team membership changes: invitation expired (not accepted within 7 days), new member joined, member left or was removed
                </Text>
              </div>
            </div>

            {/* Security Alert Level - Admin only */}
            <div style={{ display: 'flex', alignItems: 'flex-start', marginBottom: 20 }}>
              <div style={{ minWidth: 44 }}>{/* Spacer to align with switches */}</div>
              <div style={{ flex: 1 }}>
                <Text strong>Security Alerts</Text>
                <Text type="secondary" style={{ marginLeft: 8, fontSize: '11px' }}>Admin only</Text>
                <br />
                <Text type="secondary" style={{ fontSize: '12px', marginBottom: 8, display: 'block' }}>
                  Get notified about security events affecting your team members
                </Text>
                <Form.Item name="securityAlertLevel" noStyle>
                  <Select style={{ width: 420 }}>
                    <Option value="critical">Critical only - MFA disabled, brute force, member left</Option>
                    <Option value="all">All events - includes password changes, new country logins</Option>
                  </Select>
                </Form.Item>
              </div>
            </div>

            <Divider style={{ margin: '16px 0' }} />

            {/* Webhook Failures - Users with prod access */}
            <div style={{ display: 'flex', alignItems: 'flex-start', marginBottom: 16 }}>
              <Form.Item name="webhookFailures" valuePropName="checked" noStyle>
                <Switch />
              </Form.Item>
              <div style={{ marginLeft: 12 }}>
                <Text strong>Webhook Failures</Text>
                <Text type="secondary" style={{ marginLeft: 8, fontSize: '11px' }}>Production only</Text>
                <br />
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  Alerts when production webhooks fail or circuit breaker trips. Sent to all users with production environment access.
                </Text>
              </div>
            </div>

            {/* Info about Approvers */}
            <Alert
              message="Approval Notifications"
              description={
                <div>
                  <Paragraph type="secondary" style={{ marginBottom: 8 }}>
                    Approval request notifications are sent directly to configured approvers and cannot be disabled. Configure approvers in the{' '}
                    <Link href="/approvers">
                      <TeamOutlined /> Approver Directory
                    </Link>
                    , then assign them to{' '}
                    <FileProtectOutlined /> <Text strong>Policies</Text> in each project.
                  </Paragraph>
                </div>
              }
              type="info"
              showIcon
              icon={<FileProtectOutlined />}
              style={{ marginTop: 8 }}
            />
          </Card>

          {/* Digest Frequency */}
          <Card
            title={
              <Space>
                <ClockCircleOutlined />
                <span>Email Digest</span>
              </Space>
            }
            style={{ marginBottom: 16 }}
          >
            <Paragraph type="secondary" style={{ marginBottom: 16 }}>
              Receive a summary of team activity, security events, and webhook failures via email.
            </Paragraph>

            <Form.Item
              label="Digest Frequency"
              name="digestFrequency"
              extra="Sent at 9am in your company's timezone. Digests are only sent when there's activity to report."
            >
              <Select size="large" style={{ width: 320 }}>
                <Option value="off">Off</Option>
                <Option value="daily">Daily (every morning at 9am)</Option>
                <Option value="weekly">Weekly (Monday morning at 9am)</Option>
              </Select>
            </Form.Item>
          </Card>
        </Form>
      )}
    </Space>
  );
}
