/**
 * Unified Webhook Configuration Page
 *
 * Handles both creating new webhooks and configuring existing ones.
 * - Route: /settings/webhooks/new - Create new webhook
 * - Route: /settings/webhooks/[id] - Configure existing webhook
 *
 * Features:
 * - Single scrollable page with 4 sections
 * - Section 1: Basic Info (name, description, URL)
 * - Section 2: Authentication (mode selection, secret management)
 * - Section 3: Payload Configuration (template editor, callback parameters)
 * - Section 4: Security (timestamp validation)
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Card,
  Button,
  Space,
  Typography,
  Form,
  Input,
  Switch,
  InputNumber,
  Divider,
  App,
  Spin,
  Modal,
  Tooltip,
  Alert,
  Select,
  Tag,
  Table,
  Empty,
} from 'antd';
import {
  ArrowLeftOutlined,
  SaveOutlined,
  ApiOutlined,
  LockOutlined,
  CodeOutlined,
  SafetyOutlined,
  ThunderboltOutlined,
  CopyOutlined,
  DeleteOutlined,
  CheckCircleOutlined,
  PauseCircleOutlined,
  ExclamationCircleOutlined,
  HistoryOutlined,
  SendOutlined,
} from '@ant-design/icons';
import { useAuth } from '@/contexts/AuthContext';
import api from '@/services/api-client';
import SecretManagement from '@/components/webhooks/SecretManagement';
import PayloadTemplateEditor from '@/components/webhooks/PayloadTemplateEditor';
import CallbackParametersConfig from '@/components/webhooks/CallbackParametersConfig';
import EnvironmentBadge, { ENVIRONMENT_CREATE_OPTIONS } from '@/components/EnvironmentBadge';
import type {
  Webhook,
  WebhookAuthMode,
  OutboundAuthType,
  WebhookCreateRequest,
  WebhookUpdateRequest,
} from '@/types/webhook';

const { Title, Text } = Typography;
const { TextArea } = Input;

// Circuit breaker event interface
interface CircuitBreakerEvent {
  webhookId: string;
  eventType: string;
  timestamp: string;
  previousState: string | null;
  newState: string;
  failureCount: number;
  failureRate: number | null;
  reason: string;
  requestId: string | null;
}

// Delivery log entry interface
interface DeliveryLogEntry {
  logId: string;
  webhookId: string;
  projectId: string | null;
  requestId: string | null;
  eventType: string;
  status: string;
  httpStatusCode: number | null;
  responseTimeMs: number | null;
  errorMessage: string | null;
  attemptNumber: number;
  createdAt: string;
  deliveredAt: string | null;
  source: string;
  payload: Record<string, unknown> | null;
}

/**
 * Generate a webhook secret client-side (same format as backend).
 * Format: whsec_{base64_encoded_32_bytes}
 */
function generateWebhookSecret(): string {
  const randomBytes = new Uint8Array(32);
  crypto.getRandomValues(randomBytes);
  // Convert to base64 and remove padding
  const base64 = btoa(String.fromCharCode(...randomBytes)).replace(/=+$/, '');
  return `whsec_${base64}`;
}

export default function WebhookPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { message, modal } = App.useApp();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const [form] = Form.useForm();

  const webhookId = params?.id as string;
  const isNewWebhook = webhookId === 'new';

  const [loading, setLoading] = useState(!isNewWebhook);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [webhook, setWebhook] = useState<Webhook | null>(null);
  const [showTestModal, setShowTestModal] = useState(false);
  const [createdWebhookId, setCreatedWebhookId] = useState<string | null>(null);
  const [formDirty, setFormDirty] = useState(false);

  // Form state
  const [authMode, setAuthMode] = useState<WebhookAuthMode>('shared_secret');
  const [outboundAuthType, setOutboundAuthType] = useState<OutboundAuthType>('hmac');
  const [outboundAuthValue, setOutboundAuthValue] = useState<string>('');
  const [outboundAuthHeader, setOutboundAuthHeader] = useState<string>('X-Signature');
  const [callbackSecret, setCallbackSecret] = useState<string>('');
  const [payloadTemplate, setPayloadTemplate] = useState<string>('');
  const [callbackOptionalFields, setCallbackOptionalFields] = useState<string[]>([]);

  // Track if new secrets have been copied (required before saving)
  const [outboundSecretCopied, setOutboundSecretCopied] = useState(false);
  const [callbackSecretCopied, setCallbackSecretCopied] = useState(false);

  // Enabled/disabled toggle state
  const [togglingEnabled, setTogglingEnabled] = useState(false);

  // Circuit breaker toggle state
  const [togglingCircuitBreaker, setTogglingCircuitBreaker] = useState(false);

  // Circuit breaker history state
  const [circuitBreakerEvents, setCircuitBreakerEvents] = useState<CircuitBreakerEvent[]>([]);
  const [loadingCircuitEvents, setLoadingCircuitEvents] = useState(false);

  // Delivery log state
  const [deliveryLogs, setDeliveryLogs] = useState<DeliveryLogEntry[]>([]);
  const [loadingDeliveryLogs, setLoadingDeliveryLogs] = useState(false);

  // Handler to toggle webhook enabled status
  const handleToggleEnabled = async () => {
    if (!webhook) return;

    setTogglingEnabled(true);
    try {
      const newEnabled = !webhook.enabled;
      await api.put(`/webhooks/${webhookId}`, { enabled: newEnabled });
      message.success(`Webhook ${newEnabled ? 'enabled' : 'disabled'}`);
      // Update local state
      setWebhook({ ...webhook, enabled: newEnabled });
    } catch (err: any) {
      message.error(err.message || 'Failed to update webhook status');
    } finally {
      setTogglingEnabled(false);
    }
  };

  // Handler to toggle circuit breaker
  const handleToggleCircuitBreaker = async () => {
    if (!webhook) return;

    setTogglingCircuitBreaker(true);
    try {
      const endpoint = webhook.circuitBreakerOpen
        ? `/webhooks/${webhookId}/reset-circuit-breaker`
        : `/webhooks/${webhookId}/open-circuit-breaker`;
      const response = await api.post(endpoint);
      const newState = response.data.circuitBreakerOpen;
      message.success(`Circuit breaker ${newState ? 'opened' : 'reset'}`);
      // Update local state
      setWebhook({ ...webhook, circuitBreakerOpen: newState });
    } catch (err: any) {
      message.error(err.message || 'Failed to toggle circuit breaker');
    } finally {
      setTogglingCircuitBreaker(false);
    }
  };

  // Fetch circuit breaker events
  const fetchCircuitBreakerEvents = async (id: string) => {
    setLoadingCircuitEvents(true);
    try {
      const response = await api.get(`/webhooks/${id}/circuit-events`);
      setCircuitBreakerEvents(response.data.events || []);
    } catch (error) {
      console.error('Failed to fetch circuit breaker events:', error);
      // Don't show error - this is supplemental info
    } finally {
      setLoadingCircuitEvents(false);
    }
  };

  // Fetch delivery logs
  const fetchDeliveryLogs = async (id: string) => {
    setLoadingDeliveryLogs(true);
    try {
      const response = await api.get(`/webhooks/${id}/delivery-logs`);
      setDeliveryLogs(response.data.logs || []);
    } catch (error) {
      console.error('Failed to fetch delivery logs:', error);
      // Don't show error - this is supplemental info
    } finally {
      setLoadingDeliveryLogs(false);
    }
  };

  useEffect(() => {
    if (isAuthenticated && user && !isNewWebhook) {
      fetchWebhook();
    }
  }, [isAuthenticated, user, webhookId]);

  const fetchWebhook = async () => {
    setLoading(true);
    try {
      const response = await api.get(`/webhooks/${webhookId}`);
      const webhookData = response.data;
      setWebhook(webhookData);

      // Populate form
      form.setFieldsValue({
        displayName: webhookData.displayName,
        description: webhookData.description,
        environmentId: webhookData.environmentId,
        url: webhookData.url,
        requireTimestamp: webhookData.requireTimestamp ?? true,
        timestampToleranceSeconds: webhookData.timestampToleranceSeconds ?? 300,
      });

      // Set state
      setAuthMode(webhookData.authMode || 'shared_secret');
      setOutboundAuthType(webhookData.outboundAuthType || 'hmac');
      setOutboundAuthHeader(webhookData.outboundAuthHeader || 'X-Signature');
      setPayloadTemplate(webhookData.payloadTemplate || '');
      setCallbackOptionalFields(webhookData.callbackOptionalFields || []);
      setFormDirty(false); // Reset dirty state after loading

      // Set secret values (will be "***REDACTED***" for existing webhooks)
      setOutboundAuthValue(webhookData.outboundAuthValue || '');
      setCallbackSecret(webhookData.callbackSecret || '');

      // Existing webhooks already have secrets configured
      setOutboundSecretCopied(true);
      setCallbackSecretCopied(true);

      // Fetch circuit breaker events in parallel
      fetchCircuitBreakerEvents(webhookId);

      // Fetch delivery logs in parallel
      fetchDeliveryLogs(webhookId);
    } catch (error: any) {
      console.error('Failed to fetch webhook:', error);
      message.error('Failed to load webhook');
      router.push('/settings/webhooks');
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    // Validate form fields first
    let values;
    try {
      values = await form.validateFields();
    } catch (formError: any) {
      // Form validation error - fields already show red borders
      message.error('Please review and fix the errors in the form');
      return;
    }

    // For new webhooks: auto-generate secrets if not provided
    // This populates the fields and triggers the copy-before-save validation
    if (isNewWebhook) {
      let secretsGenerated = false;

      // Generate outbound secret if not provided (for HMAC auth)
      if (outboundAuthType === 'hmac' && !outboundAuthValue) {
        const generatedSecret = generateWebhookSecret();
        setOutboundAuthValue(generatedSecret);
        setOutboundSecretCopied(false);
        secretsGenerated = true;
      }

      // Generate callback secret if separate credentials mode and not provided
      if (authMode === 'separate_credentials' && !callbackSecret) {
        const generatedCallbackSecret = generateWebhookSecret();
        setCallbackSecret(generatedCallbackSecret);
        setCallbackSecretCopied(false);
        secretsGenerated = true;
      }

      // If we generated secrets, show message and return (user must copy first)
      if (secretsGenerated) {
        message.warning('Secret(s) generated! Please copy them before saving.');
        return;
      }
    }

    // Submit to API
    try {
      setSaving(true);

      const payload: WebhookCreateRequest | WebhookUpdateRequest = {
        displayName: values.displayName,
        description: values.description,
        environmentId: values.environmentId,
        url: values.url,
        authMode,
        outboundAuthType,
        outboundAuthValue: outboundAuthValue || undefined,
        outboundAuthHeader,
        requireTimestamp: values.requireTimestamp,
        timestampToleranceSeconds: values.timestampToleranceSeconds,
        payloadTemplate: payloadTemplate || undefined,
        callbackOptionalFields: callbackOptionalFields.length > 0 ? callbackOptionalFields : undefined,
        webhookType: 'system_approver',
        events: ['all'], // System approver webhooks listen to all events
      };

      if (isNewWebhook) {
        const response = await api.post('/webhooks', payload);
        const newWebhookId = response.data.webhook.webhookId;

        // Show test modal (no secret display needed - user already copied)
        setCreatedWebhookId(newWebhookId);
        setShowTestModal(true);
      } else {
        await api.put(`/webhooks/${webhookId}`, payload);
        message.success('Webhook updated successfully');
        await fetchWebhook();
        setFormDirty(false); // Reset dirty state after successful save
      }
    } catch (error: any) {
      console.error('Failed to save webhook:', error);

      // Extract detailed error message
      const errorData = error.response?.data || error.data || error;
      let errorTitle = 'Failed to save webhook';
      let errorDetails: string[] = [];

      if (errorData.details?.validation_errors && Array.isArray(errorData.details.validation_errors)) {
        // Extract validation error messages from array
        errorDetails = errorData.details.validation_errors.map((err: any) => {
          if (typeof err === 'string') return err;
          if (err.message) return err.message;
          if (err.msg) return err.msg;
          if (err.field && err.message) return `${err.field}: ${err.message}`;
          if (err.loc && err.msg) return `${err.loc.join('.')}: ${err.msg}`;
          return JSON.stringify(err);
        });
      } else if (errorData.details && typeof errorData.details === 'object') {
        // Fallback for other detail structures
        errorDetails = Object.entries(errorData.details)
          .filter(([key]) => key !== 'validation_errors' && key !== 'error_count')
          .map(([field, msg]) => `${field}: ${msg}`);
      } else if (errorData.detail) {
        errorDetails = [errorData.detail];
      } else if (errorData.message) {
        errorDetails = [errorData.message];
      } else if (error.message) {
        errorDetails = [error.message];
      }

      // Show error in modal for better visibility
      modal.error({
        title: errorTitle,
        content: (
          <div>
            {errorDetails.map((detail, index) => (
              <div key={index} style={{ marginBottom: 8 }}>
                {detail}
              </div>
            ))}
            {errorData.documentationUrl && (
              <div style={{ marginTop: 16 }}>
                <Text type="secondary">
                  For more information, see:{' '}
                  <a href={errorData.documentationUrl} target="_blank" rel="noopener noreferrer">
                    {errorData.documentationUrl}
                  </a>
                </Text>
              </div>
            )}
          </div>
        ),
        width: 600,
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTestWebhook = async () => {
    try {
      setTesting(true);
      const response = await api.post(`/webhooks/${webhookId}/test`);
      const result = response.data;

      if (result.success) {
        message.success(`Test successful (HTTP ${result.statusCode}) - ${result.deliveryTimeMs}ms`);
      } else {
        message.error(result.message || 'Test failed');
      }
    } catch (error: any) {
      console.error('Failed to test webhook:', error);
      message.error(error.response?.data?.detail || error.message || 'Failed to test webhook');
    } finally {
      setTesting(false);
    }
  };

  if (authLoading || loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <ApiOutlined style={{ marginRight: 8, color: '#722ed1' }} />
            {isNewWebhook ? 'Create Webhook' : 'Configure Webhook'}
          </Title>
          <Text type="secondary">
            {isNewWebhook
              ? 'Set up a new webhook for external system approvers'
              : 'Update webhook configuration and authentication'}
          </Text>
        </div>
      </div>

      {/* Configuration Form */}
      <Form
        form={form}
        layout="vertical"
        initialValues={{
          environmentId: null, // Global by default
          requireTimestamp: true,
          timestampToleranceSeconds: 300,
        }}
        onValuesChange={() => setFormDirty(true)}
      >
        {/* Section 1: Basic Info */}
        <Card title={<><ApiOutlined /> Basic Information</>} style={{ marginBottom: 24 }}>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {/* Webhook ID - only for existing webhooks */}
            {!isNewWebhook && webhook && (
              <div style={{ marginBottom: 8 }}>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Webhook ID
                </Text>
                <div style={{ marginTop: 4 }}>
                  <Text
                    copyable={{ text: webhook.webhookId, tooltips: ['Copy ID', 'Copied!'] }}
                    style={{ fontFamily: 'monospace', fontSize: '13px' }}
                  >
                    {webhook.webhookId}
                  </Text>
                </div>
              </div>
            )}

            {/* Environment scope */}
            {isNewWebhook ? (
              <Form.Item
                label="Environment Scope"
                name="environmentId"
                extra="Restrict this webhook to specific project environments"
                rules={[{
                  validator: (_, value) => {
                    // Allow null (global) but require a selection
                    if (value === undefined) {
                      return Promise.reject(new Error('Please select an environment'));
                    }
                    return Promise.resolve();
                  }
                }]}
              >
                <Select size="large" allowClear={false}>
                  {ENVIRONMENT_CREATE_OPTIONS.map(opt => (
                    <Select.Option key={opt.value ?? 'all'} value={opt.value}>
                      <EnvironmentBadge environmentId={opt.value} showTooltip={false} />
                    </Select.Option>
                  ))}
                </Select>
              </Form.Item>
            ) : webhook && (
              <Alert
                message={
                  <Space>
                    <span>Environment:</span>
                    <EnvironmentBadge environmentId={webhook.environmentId} />
                  </Space>
                }
                description="Environment scope cannot be changed after creation. Create a new webhook if you need a different environment."
                type="info"
                showIcon
              />
            )}

            {/* Webhook Status - only for existing webhooks */}
            {!isNewWebhook && webhook && (
              <div style={{ marginBottom: 16 }}>
                <Space direction="vertical" size="small" style={{ width: '100%' }}>
                  <Text strong>Webhook Status</Text>
                  {webhook.circuitBreakerOpen ? (
                    <Tag color="red" icon={<ExclamationCircleOutlined />}>
                      Circuit Breaker Open
                    </Tag>
                  ) : webhook.enabled ? (
                    <Tag color="green" icon={<CheckCircleOutlined />}>
                      Active
                    </Tag>
                  ) : (
                    <Tag color="orange" icon={<PauseCircleOutlined />}>
                      Disabled
                    </Tag>
                  )}

                  {/* Action buttons below status */}
                  <Space style={{ marginTop: 8 }}>
                    <Button
                      size="small"
                      type={webhook.enabled ? 'default' : 'primary'}
                      danger={webhook.enabled}
                      loading={togglingEnabled}
                      onClick={handleToggleEnabled}
                      icon={webhook.enabled ? <PauseCircleOutlined /> : <CheckCircleOutlined />}
                    >
                      {webhook.enabled ? 'Disable' : 'Enable'}
                    </Button>
                    <Button
                      size="small"
                      type={webhook.circuitBreakerOpen ? 'primary' : 'default'}
                      loading={togglingCircuitBreaker}
                      onClick={handleToggleCircuitBreaker}
                      icon={<ExclamationCircleOutlined />}
                    >
                      {webhook.circuitBreakerOpen ? 'Reset Circuit Breaker' : 'Open Circuit Breaker'}
                    </Button>
                  </Space>

                  {webhook.circuitBreakerOpen && (
                    <Alert
                      message="This webhook is failing and has been automatically paused."
                      description="Fix the webhook endpoint issue, then click 'Reset Circuit Breaker'."
                      type="error"
                      showIcon
                      style={{ marginTop: 8 }}
                    />
                  )}
                  {!webhook.enabled && !webhook.circuitBreakerOpen && (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      Disabled webhooks will not receive notifications. Enable when ready to use.
                    </Text>
                  )}
                </Space>
              </div>
            )}

            <Form.Item
              label="Webhook Name"
              name="displayName"
              rules={[
                { required: true, message: 'Please enter a webhook name' },
                { min: 3, message: 'Name must be at least 3 characters' },
              ]}
            >
              <Input placeholder="e.g., ServiceNow Approver" />
            </Form.Item>

            <Form.Item
              label="Description"
              name="description"
            >
              <TextArea
                placeholder="Optional description"
                rows={3}
              />
            </Form.Item>

            <Form.Item
              label="Webhook URL"
              name="url"
              rules={[
                { required: true, message: 'Please enter a webhook URL' },
                { type: 'url', message: 'Please enter a valid HTTPS URL' },
                {
                  validator: (_, value) => {
                    if (value && !value.startsWith('https://')) {
                      return Promise.reject('URL must use HTTPS');
                    }
                    return Promise.resolve();
                  },
                },
              ]}
            >
              <Input placeholder="https://your-system.com/webhooks/lassare" />
            </Form.Item>

            <Text type="secondary" style={{ fontSize: '12px' }}>
              Lassare will send approval requests to this endpoint
            </Text>
          </Space>
        </Card>

        {/* Section 2: Authentication */}
        <div style={{ marginBottom: 24 }}>
          <SecretManagement
            authMode={authMode}
            onAuthModeChange={(mode) => {
              setAuthMode(mode);
              setFormDirty(true);
            }}
            outboundAuthType={outboundAuthType}
            outboundAuthValue={outboundAuthValue}
            outboundAuthHeader={outboundAuthHeader}
            onOutboundAuthChange={(type, value, header) => {
              setOutboundAuthType(type);
              setOutboundAuthValue(value || '');
              setOutboundAuthHeader(header || 'X-Signature');
              setFormDirty(true);
            }}
            callbackSecret={callbackSecret}
            onCallbackSecretChange={(secret) => {
              setCallbackSecret(secret);
              setFormDirty(true);
            }}
            showOutbound={true}
            showInbound={true}
            onSecretCopied={(secretType) => {
              if (secretType === 'outbound') {
                setOutboundSecretCopied(true);
              } else if (secretType === 'callback') {
                setCallbackSecretCopied(true);
              }
            }}
            onSecretRegenerated={(secretType) => {
              // Reset copy status when regenerating
              if (secretType === 'outbound') {
                setOutboundSecretCopied(false);
              } else if (secretType === 'callback') {
                setCallbackSecretCopied(false);
              }
            }}
          />
        </div>

        {/* Section 3: Payload Configuration */}
        <div style={{ marginBottom: 24 }}>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <PayloadTemplateEditor
              value={payloadTemplate}
              onChange={(template) => {
                setPayloadTemplate(template);
                setFormDirty(true);
              }}
            />

            <CallbackParametersConfig
              selectedOptionalFields={callbackOptionalFields}
              onChange={(fields) => {
                setCallbackOptionalFields(fields);
                setFormDirty(true);
              }}
            />
          </Space>
        </div>

        {/* Section 4: Security */}
        <Card title={<><SafetyOutlined /> Security</>} style={{ marginBottom: 24 }}>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div>
              <Title level={5}>Timestamp Validation</Title>
            </div>

            <Alert
              message="Prevent Replay Attacks"
              description={
                <div>
                  <div style={{ marginBottom: 8 }}>
                    When enabled, the external system must include a current timestamp when sending decision callbacks to Lassare.
                    This ensures the callback signature was generated recently.
                  </div>
                  <div style={{ fontSize: '12px', fontStyle: 'italic' }}>
                    Note: This does NOT limit how long approvals can take. The timestamp validates when the callback is sent, not when the approval was made.
                  </div>
                </div>
              }
              type="info"
              showIcon
              style={{ marginBottom: 16 }}
            />

            <Form.Item
              label="Require Timestamp Validation"
              name="requireTimestamp"
              valuePropName="checked"
              tooltip="External system must include timestamp in X-Lassare-Signature header"
            >
              <Switch />
            </Form.Item>

            <Form.Item noStyle shouldUpdate={(prev, curr) => prev.requireTimestamp !== curr.requireTimestamp}>
              {({ getFieldValue }) =>
                getFieldValue('requireTimestamp') ? (
                  <>
                    <Form.Item
                      label="Timestamp Tolerance (seconds)"
                      name="timestampToleranceSeconds"
                      tooltip="Maximum age of the callback request before rejection (prevents replay attacks)"
                    >
                      <InputNumber
                        min={60}
                        max={3600}
                        step={60}
                        style={{ width: '200px' }}
                      />
                    </Form.Item>

                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      Recommended: 300 seconds (5 minutes). Callback requests with timestamps older than this will be rejected.
                    </Text>
                  </>
                ) : null
              }
            </Form.Item>
          </Space>
        </Card>
      </Form>

      {/* Availability History - only for existing webhooks */}
      {!isNewWebhook && (
        <Card
          title={<><HistoryOutlined /> Availability History</>}
          style={{ marginBottom: 24 }}
        >
          {loadingCircuitEvents ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Spin tip="Loading availability history..." />
            </div>
          ) : circuitBreakerEvents.length === 0 ? (
            <Empty description="No availability events recorded" />
          ) : (
            <Table
              dataSource={circuitBreakerEvents}
              rowKey={(record) => `${record.timestamp}-${record.eventType}`}
              size="small"
              pagination={{ pageSize: 10 }}
              columns={[
                {
                  title: 'Time',
                  dataIndex: 'timestamp',
                  key: 'timestamp',
                  width: 180,
                  render: (ts: string) => {
                    try {
                      return new Date(ts).toLocaleString();
                    } catch {
                      return ts;
                    }
                  },
                },
                {
                  title: 'Event',
                  dataIndex: 'eventType',
                  key: 'eventType',
                  width: 120,
                  render: (eventType: string) => {
                    const colors: Record<string, string> = {
                      opened: 'red',
                      closed: 'green',
                      half_open: 'orange',
                      reset: 'blue',
                      disabled: 'volcano',
                      enabled: 'cyan',
                    };
                    return (
                      <Tag color={colors[eventType] || 'default'}>
                        {eventType.replace(/_/g, ' ').toUpperCase()}
                      </Tag>
                    );
                  },
                },
                {
                  title: 'State Change',
                  key: 'stateChange',
                  width: 200,
                  render: (_: unknown, record: CircuitBreakerEvent) => {
                    const stateColors: Record<string, string> = {
                      open: 'red',
                      closed: 'green',
                      half_open: 'orange',
                      enabled: 'cyan',
                      disabled: 'volcano',
                    };
                    return (
                      <span>
                        {record.previousState && (
                          <>
                            <Tag color={stateColors[record.previousState] || 'default'}>{record.previousState}</Tag>
                            {' → '}
                          </>
                        )}
                        <Tag color={stateColors[record.newState] || 'default'}>
                          {record.newState}
                        </Tag>
                      </span>
                    );
                  },
                },
                {
                  title: 'Failures',
                  dataIndex: 'failureCount',
                  key: 'failureCount',
                  width: 80,
                  render: (count: number) => count || '-',
                },
                {
                  title: 'Reason',
                  dataIndex: 'reason',
                  key: 'reason',
                  ellipsis: true,
                },
              ]}
            />
          )}
        </Card>
      )}

      {/* Delivery Log - only for existing webhooks */}
      {!isNewWebhook && (
        <Card
          title={<><SendOutlined /> Delivery Log</>}
          style={{ marginBottom: 24 }}
        >
          {loadingDeliveryLogs ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Spin tip="Loading delivery logs..." />
            </div>
          ) : deliveryLogs.length === 0 ? (
            <Empty description="No delivery logs recorded" />
          ) : (
            <Table
              dataSource={deliveryLogs}
              rowKey={(record) => record.logId}
              size="small"
              pagination={{ pageSize: 10 }}
              columns={[
                {
                  title: 'Time',
                  dataIndex: 'createdAt',
                  key: 'createdAt',
                  width: 160,
                  render: (ts: string) => {
                    try {
                      return new Date(ts).toLocaleString();
                    } catch {
                      return ts;
                    }
                  },
                },
                {
                  title: 'Event',
                  dataIndex: 'eventType',
                  key: 'eventType',
                  width: 140,
                  render: (eventType: string) => (
                    <Tag>{eventType}</Tag>
                  ),
                },
                {
                  title: 'Status',
                  dataIndex: 'status',
                  key: 'status',
                  width: 90,
                  render: (status: string) => (
                    <Tag color={status === 'success' ? 'green' : 'red'}>
                      {status.toUpperCase()}
                    </Tag>
                  ),
                },
                {
                  title: 'HTTP',
                  dataIndex: 'httpStatusCode',
                  key: 'httpStatusCode',
                  width: 70,
                  render: (code: number | null) => code || '-',
                },
                {
                  title: 'Latency',
                  dataIndex: 'responseTimeMs',
                  key: 'responseTimeMs',
                  width: 80,
                  render: (ms: number | null) => ms ? `${ms}ms` : '-',
                },
                {
                  title: 'Request',
                  dataIndex: 'requestId',
                  key: 'requestId',
                  width: 120,
                  ellipsis: true,
                  render: (requestId: string | null) => requestId ? (
                    <Text copyable={{ text: requestId }} style={{ fontSize: 12 }}>
                      {requestId.substring(0, 12)}...
                    </Text>
                  ) : '-',
                },
                {
                  title: 'Project',
                  dataIndex: 'projectId',
                  key: 'projectId',
                  width: 100,
                  ellipsis: true,
                  render: (projectId: string | null) => projectId ? (
                    <Text copyable={{ text: projectId }} style={{ fontSize: 12 }}>
                      {projectId.substring(0, 8)}...
                    </Text>
                  ) : '-',
                },
                {
                  title: 'Source',
                  dataIndex: 'source',
                  key: 'source',
                  width: 80,
                  render: (source: string) => (
                    <Tag color={source === 'test' ? 'orange' : 'blue'}>
                      {source.toUpperCase()}
                    </Tag>
                  ),
                },
                {
                  title: 'Error',
                  key: 'error',
                  ellipsis: true,
                  render: (_: unknown, record: DeliveryLogEntry) => {
                    if (!record.errorMessage) return '-';

                    const tooltipContent = record.payload ? (
                      <div style={{ maxWidth: 400 }}>
                        <div style={{ marginBottom: 8 }}>{record.errorMessage}</div>
                        <div style={{ fontSize: 11, color: '#999' }}>Payload:</div>
                        <pre style={{ fontSize: 10, margin: 0, maxHeight: 200, overflow: 'auto' }}>
                          {JSON.stringify(record.payload, null, 2)}
                        </pre>
                      </div>
                    ) : record.errorMessage;

                    return (
                      <Tooltip title={tooltipContent} overlayStyle={{ maxWidth: 450 }}>
                        <Text type="danger" ellipsis style={{ cursor: 'help' }}>
                          {record.errorMessage}
                        </Text>
                      </Tooltip>
                    );
                  },
                },
              ]}
            />
          )}
        </Card>
      )}

      {/* Bottom Actions */}
      <Card>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          {!isNewWebhook ? (
            <Button
              danger
              icon={<DeleteOutlined />}
              onClick={() => {
                modal.confirm({
                  title: 'Delete Webhook',
                  content: `Are you sure you want to delete this webhook? This action cannot be undone.`,
                  okText: 'Delete',
                  okType: 'danger',
                  cancelText: 'Cancel',
                  onOk: async () => {
                    try {
                      await api.delete(`/webhooks/${webhookId}`);
                      message.success('Webhook deleted successfully');
                      router.push('/settings/webhooks');
                    } catch (error: any) {
                      console.error('Failed to delete webhook:', error);
                      message.error(error.response?.data?.message || error.message || 'Failed to delete webhook');
                    }
                  },
                });
              }}
              size="large"
            >
              Delete Webhook
            </Button>
          ) : (
            <div />
          )}
          <Space>
            <Button onClick={() => router.push('/settings/webhooks')} size="large">
              Cancel
            </Button>
            {!isNewWebhook && (
              <Tooltip title={formDirty ? "Save changes before testing" : ""}>
                <Button
                  icon={<ThunderboltOutlined />}
                  onClick={handleTestWebhook}
                  loading={testing}
                  disabled={formDirty}
                  size="large"
                >
                  Test Webhook
                </Button>
              </Tooltip>
            )}
            {/* Show copy secret buttons for new webhooks with uncoppied secrets */}
            {isNewWebhook && outboundAuthValue && outboundAuthValue !== "***REDACTED***" && !outboundSecretCopied && (
              <Button
                type="default"
                icon={<CopyOutlined />}
                onClick={() => {
                  navigator.clipboard.writeText(outboundAuthValue);
                  message.success('Outbound secret copied to clipboard');
                  setOutboundSecretCopied(true);
                }}
                size="large"
              >
                Copy Outbound Secret
              </Button>
            )}
            {isNewWebhook && authMode === 'separate_credentials' && callbackSecret && callbackSecret !== "***REDACTED***" && !callbackSecretCopied && (
              <Button
                type="default"
                icon={<CopyOutlined />}
                onClick={() => {
                  navigator.clipboard.writeText(callbackSecret);
                  message.success('Callback secret copied to clipboard');
                  setCallbackSecretCopied(true);
                }}
                size="large"
              >
                Copy Callback Secret
              </Button>
            )}
            <Tooltip title={
              isNewWebhook && (
                (outboundAuthValue && !outboundSecretCopied) ||
                (authMode === 'separate_credentials' && callbackSecret && !callbackSecretCopied)
              ) ? "Please copy the secret(s) before saving" : ""
            }>
              <Button
                type="primary"
                icon={<SaveOutlined />}
                onClick={handleSave}
                loading={saving}
                disabled={
                  isNewWebhook && (
                    (outboundAuthValue && outboundAuthValue !== "***REDACTED***" && !outboundSecretCopied) ||
                    (authMode === 'separate_credentials' && callbackSecret && callbackSecret !== "***REDACTED***" && !callbackSecretCopied)
                  )
                }
                size="large"
              >
                {isNewWebhook ? 'Create Webhook' : 'Save Changes'}
              </Button>
            </Tooltip>
          </Space>
        </div>
      </Card>

      {/* Test Webhook Modal (shown after creation) */}
      <Modal
        open={showTestModal}
        title="Webhook Created Successfully!"
        onCancel={() => {
          setShowTestModal(false);
          router.push('/settings/webhooks');
        }}
        footer={[
          <Button
            key="done"
            onClick={() => {
              setShowTestModal(false);
              router.push('/settings/webhooks');
            }}
          >
            Done
          </Button>,
          <Button
            key="test"
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={testing}
            onClick={async () => {
              if (createdWebhookId) {
                setTesting(true);
                try {
                  const response = await api.post(`/webhooks/${createdWebhookId}/test`);
                  const result = response.data;

                  if (result.success) {
                    message.success(`Test successful (HTTP ${result.statusCode}) - ${result.deliveryTimeMs}ms`);
                    setShowTestModal(false);
                    router.push('/settings/webhooks');
                  } else {
                    modal.error({
                      title: 'Test Failed',
                      content: result.message || 'The webhook test failed.',
                    });
                  }
                } catch (error: any) {
                  console.error('Failed to test webhook:', error);
                  modal.error({
                    title: 'Test Failed',
                    content: error.response?.data?.detail || error.message || 'Failed to test webhook.',
                  });
                } finally {
                  setTesting(false);
                }
              }
            }}
          >
            Test Now
          </Button>,
        ]}
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Text>Your webhook has been created and is ready to receive events.</Text>
          <Text type="secondary">
            Would you like to send a test request to verify your webhook integration?
          </Text>
        </Space>
      </Modal>
    </Space>
  );
}
