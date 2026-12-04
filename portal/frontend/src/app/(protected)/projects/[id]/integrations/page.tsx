/**
 * Test Approval Flow Page
 *
 * Allows developers to test the complete Lassare approval workflow before going live.
 * Replaces the old Integration Testing page that tested individual channels.
 *
 * Features:
 * - Select approval policy from project's configured policies
 * - Configure test request: title, description, sample payload
 * - Send real test request to Gateway
 * - Display result: Request ID, status, notification recipients, approval link
 * - Show integration code snippets (Python, JavaScript, cURL)
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Card,
  Form,
  Input,
  Button,
  Space,
  Typography,
  Alert,
  Spin,
  Select,
  Tabs,
  Result,
  Tag,
  Tooltip,
  message,
  Divider,
  Collapse,
  Radio,
  Checkbox,
} from 'antd';
import {
  PlayCircleOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  CopyOutlined,
  CodeOutlined,
  ExperimentOutlined,
  KeyOutlined,
  DownOutlined,
  ApiOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;
const { TextArea } = Input;
const { TabPane } = Tabs;

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
}

interface Policy {
  policyId: string;
  displayName: string;
  description?: string;
  isDefault: boolean;
  approvers: string[];
  urgency: string;
  hasSystemApprover?: boolean;
  systemApproverWebhookId?: string | null;
}

interface APIKey {
  keyId: string;
  name: string;
  keyPrefix: string;
  environment: string;
  active: boolean;
}

interface CodeSnippet {
  language: string;
  label: string;
  code: string;
}

interface WebhookApproverInfo {
  webhookId: string;
  displayName: string;
}

interface TestResult {
  success: boolean;
  requestId?: string;
  status?: string;
  assignees?: string[];
  webhookApprovers?: WebhookApproverInfo[];
  approvalLink?: string;
  error?: string;
  codeSnippets: CodeSnippet[];
}

export default function TestApprovalFlowPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { setItems: setBreadcrumbs } = useBreadcrumb();

  const [project, setProject] = useState<Project | null>(null);
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [apiKeys, setApiKeys] = useState<APIKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [isPolling, setIsPolling] = useState(false);
  const [liveStatus, setLiveStatus] = useState<{
    status: string;
    decidedBy?: string;
    decidedAt?: string;
    comment?: string;
  } | null>(null);
  const pollingIntervalRef = React.useRef<NodeJS.Timeout | null>(null);
  const testResultRef = React.useRef<HTMLDivElement>(null);

  // Form state
  const [form] = Form.useForm();
  const [webhookCallbackForm] = Form.useForm();
  const [selectedApiKeyId, setSelectedApiKeyId] = useState<string>('');
  const [manualApiKey, setManualApiKey] = useState<string>('');
  const [selectedPolicyId, setSelectedPolicyId] = useState<string | null>(null);
  const [testMethod, setTestMethod] = useState<'python_sdk' | 'javascript_sdk'>('python_sdk');
  const [includeCustomMetadata, setIncludeCustomMetadata] = useState(false);
  const [webhookCallbackLoading, setWebhookCallbackLoading] = useState(false);
  const [webhookCallbackResult, setWebhookCallbackResult] = useState<{ success: boolean; message: string } | null>(null);

  // Webhook payload preview state
  const [payloadPreview, setPayloadPreview] = useState<{ payload: object } | null>(null);
  const [payloadPreviewLoading, setPayloadPreviewLoading] = useState(false);
  const payloadPreviewTimeoutRef = React.useRef<NodeJS.Timeout | null>(null);

  const projectId = params?.id as string;

  // Redirect to signin if not authenticated
  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch project, policies, and API keys
  const fetchData = useCallback(async () => {
    if (!isAuthenticated || !projectId) return;

    setLoading(true);
    try {
      // Fetch in parallel
      const [projectRes, policiesRes, apiKeysRes] = await Promise.all([
        api.get(`/projects/${projectId}`),
        api.get(`/projects/${projectId}/policies`),
        api.get('/api-keys'),
      ]);

      const projectData = projectRes.data as Record<string, unknown>;
      setProject({
        projectId: (projectData.project_id || projectData.projectId) as string,
        projectName: (projectData.project_name || projectData.projectName) as string,
        environmentId: (projectData.environment_id || projectData.environmentId) as string,
      });

      // Set policies (sorted alphabetically by displayName)
      const policiesResData = policiesRes.data as { policies?: Policy[] };
      const policiesData = (policiesResData.policies || []).sort((a, b) =>
        a.displayName.localeCompare(b.displayName)
      );
      setPolicies(policiesData);

      // Auto-select policy:
      // 1. If there's a default policy → use it
      // 2. If only 1 policy exists → use it (even if not default)
      const defaultPolicy = policiesData.find((p: Policy) => p.isDefault);
      if (defaultPolicy) {
        form.setFieldValue('policyId', defaultPolicy.policyId);
        setSelectedPolicyId(defaultPolicy.policyId);
      } else if (policiesData.length === 1) {
        form.setFieldValue('policyId', policiesData[0].policyId);
        setSelectedPolicyId(policiesData[0].policyId);
      }

      // Set API keys (filter by environment or 'all', sorted alphabetically by name)
      const apiKeysResData = apiKeysRes.data as { apiKeys?: APIKey[] };
      const keysData = apiKeysResData.apiKeys || [];
      const envId = (projectData.environment_id || projectData.environmentId) as string;
      const filteredKeys = keysData
        .filter((k: APIKey) => k.active && (k.environment === envId || k.environment === 'all'))
        .sort((a, b) => a.name.localeCompare(b.name));
      setApiKeys(filteredKeys);

    } catch (error) {
      console.error('Failed to fetch data:', error);
      message.error('Failed to load project data');
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated, projectId, form]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Cleanup polling and preview timeout on unmount
  useEffect(() => {
    return () => {
      if (pollingIntervalRef.current) {
        clearInterval(pollingIntervalRef.current);
      }
      if (payloadPreviewTimeoutRef.current) {
        clearTimeout(payloadPreviewTimeoutRef.current);
      }
    };
  }, []);

  // Fetch webhook payload preview (debounced)
  const fetchPayloadPreview = useCallback(async () => {
    const selectedPolicy = policies.find(p => p.policyId === selectedPolicyId);
    if (!selectedPolicy?.systemApproverWebhookId) {
      setPayloadPreview(null);
      return;
    }

    setPayloadPreviewLoading(true);
    try {
      const formValues = form.getFieldsValue();
      let contextPayload = null;
      if (includeCustomMetadata && formValues.payload) {
        try {
          contextPayload = JSON.parse(formValues.payload);
        } catch {
          // Invalid JSON, skip context payload
        }
      }

      const response = await api.post(`/webhooks/${selectedPolicy.systemApproverWebhookId}/preview-payload`, {
        title: formValues.title || 'Test Approval Request',
        description: formValues.description || '',
        urgency: formValues.urgency || 'standard',
        contextPayload,
      });

      setPayloadPreview(response.data);
    } catch (error) {
      console.error('Failed to fetch payload preview:', error);
      setPayloadPreview(null);
    } finally {
      setPayloadPreviewLoading(false);
    }
  }, [policies, selectedPolicyId, form, includeCustomMetadata]);

  // Debounced preview update when form changes
  const schedulePayloadPreview = useCallback(() => {
    if (payloadPreviewTimeoutRef.current) {
      clearTimeout(payloadPreviewTimeoutRef.current);
    }
    payloadPreviewTimeoutRef.current = setTimeout(() => {
      fetchPayloadPreview();
    }, 500); // 500ms debounce
  }, [fetchPayloadPreview]);

  // Fetch preview when policy changes or on initial load
  useEffect(() => {
    const selectedPolicy = policies.find(p => p.policyId === selectedPolicyId);
    if (selectedPolicy?.hasSystemApprover && selectedPolicy?.systemApproverWebhookId) {
      fetchPayloadPreview();
    } else {
      setPayloadPreview(null);
    }
  }, [selectedPolicyId, policies, fetchPayloadPreview]);

  // Poll for request status
  const startPolling = useCallback((requestId: string, apiKey: string) => {
    // Clear any existing polling
    if (pollingIntervalRef.current) {
      clearInterval(pollingIntervalRef.current);
    }

    setIsPolling(true);
    setLiveStatus({ status: 'pending' });

    const pollStatus = async () => {
      try {
        const response = await api.get(
          `/projects/${projectId}/request-status/${requestId}?apiKey=${encodeURIComponent(apiKey)}`
        );
        const data = response.data as {
          status: string;
          decidedBy?: string;
          decidedAt?: string;
          comment?: string;
        };

        setLiveStatus(data);

        // Stop polling if decision was made
        if (data.status !== 'pending') {
          if (pollingIntervalRef.current) {
            clearInterval(pollingIntervalRef.current);
            pollingIntervalRef.current = null;
          }
          setIsPolling(false);

          // Show success/rejection message
          if (data.status === 'approved') {
            message.success(`Request approved by ${data.decidedBy || 'approver'}!`);
          } else if (data.status === 'rejected') {
            message.warning(`Request rejected: ${data.comment || 'No reason provided'}`);
          } else if (data.status === 'expired') {
            message.info('Request expired without a decision');
          }
        }
      } catch (error) {
        console.error('Failed to poll status:', error);
        // Don't stop polling on error, just log it
      }
    };

    // Poll immediately, then every 5 seconds
    pollStatus();
    pollingIntervalRef.current = setInterval(pollStatus, 5000);
  }, [projectId]);

  // Stop polling
  const stopPolling = useCallback(() => {
    if (pollingIntervalRef.current) {
      clearInterval(pollingIntervalRef.current);
      pollingIntervalRef.current = null;
    }
    setIsPolling(false);
  }, []);

  // Set breadcrumbs when project is loaded
  useEffect(() => {
    if (project) {
      setBreadcrumbs([
        { title: 'Projects', href: '/projects' },
        { title: project.projectName, href: `/projects/${projectId}` },
        { title: 'Test Flow' },
      ]);
    }
  }, [project, projectId, setBreadcrumbs]);

  // Handle form submission
  const handleTest = async (values: any) => {
    // Get API key
    let apiKey = manualApiKey;
    if (selectedApiKeyId && !manualApiKey) {
      // User selected a key but we don't have the plaintext
      // They need to enter it manually
      message.warning('Please enter your API key. For security, we cannot retrieve stored keys.');
      return;
    }

    if (!apiKey) {
      message.error('Please enter an API key');
      return;
    }

    setTesting(true);
    setTestResult(null);
    setLiveStatus(null);
    stopPolling();

    try {
      // Parse payload JSON only if custom metadata is enabled
      let payload: Record<string, any> | undefined = undefined;
      if (includeCustomMetadata && values.payload) {
        try {
          payload = JSON.parse(values.payload);
        } catch (e) {
          message.error('Invalid JSON in payload field');
          setTesting(false);
          return;
        }
      }

      const requestBody: any = {
        apiKey: apiKey,
        policyId: values.policyId || null,
        title: values.title || 'Test Approval Request',
        description: values.description || null,
        payload: payload || {},  // Empty object if not included
        urgency: values.urgency || null,
        testMethod: testMethod,
      };

      // Add callback parameters if testing agent callback
      if (values.testAgentCallback && values.callbackUrl) {
        requestBody.callbackUrl = values.callbackUrl;
        if (values.callbackSecret) {
          requestBody.callbackSecret = values.callbackSecret;
        }
      }

      const response = await api.post(`/projects/${projectId}/test-approval`, requestBody);

      const result = response.data as TestResult;
      setTestResult(result);

      // Auto-scroll to test result after a short delay (for DOM update)
      setTimeout(() => {
        testResultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 100);

      if (result.success) {
        message.success('Test request sent successfully!');
        // Start polling for status updates
        if (result.requestId && apiKey) {
          startPolling(result.requestId, apiKey);
        }
      } else {
        message.error('Test request failed');
      }
    } catch (error: any) {
      console.error('Test failed:', error);
      setTestResult({
        success: false,
        error: error.response?.data?.detail || error.message || 'Unknown error',
        codeSnippets: [],
      });
      message.error('Failed to send test request');
    } finally {
      setTesting(false);
    }
  };

  // Copy code to clipboard
  const copyToClipboard = (code: string) => {
    navigator.clipboard.writeText(code);
    message.success('Copied to clipboard!');
  };

  // Handle webhook callback test
  const handleWebhookCallback = async (values: any) => {
    if (!testResult?.requestId) {
      message.error('No test request ID available');
      return;
    }

    setWebhookCallbackLoading(true);
    setWebhookCallbackResult(null);

    try {
      const response = await api.post(`/projects/${projectId}/test-webhook-callback`, {
        requestId: testResult.requestId,
        decision: values.decision,
        decidedBy: values.decidedBy || 'Test User',
        reason: values.reason || null,
      });

      const result = response.data as { success: boolean; message: string };
      setWebhookCallbackResult(result);

      if (result.success) {
        message.success('Webhook callback test successful!');
      } else {
        message.error('Webhook callback test failed');
      }
    } catch (error: any) {
      console.error('Webhook callback test failed:', error);
      const errorMessage = error.response?.data?.detail || error.message || 'Unknown error';
      setWebhookCallbackResult({
        success: false,
        message: errorMessage,
      });
      message.error('Failed to test webhook callback');
    } finally {
      setWebhookCallbackLoading(false);
    }
  };

  // Get default tab based on test method
  const getDefaultTabKey = (method: string): string => {
    // Map test method to corresponding code snippet index
    // Snippets are returned in order: Python SDK, REST API (Python), JavaScript SDK, REST API (JavaScript), REST API (cURL)
    switch (method) {
      case 'python_sdk':
        return 'python-0'; // Python SDK tab
      case 'javascript_sdk':
        return 'javascript-2'; // JavaScript SDK tab
      default:
        return 'python-0'; // Default to Python SDK
    }
  };

  // Show loading spinner while checking auth
  if (authLoading || !isAuthenticated) {
    return null;
  }

  // Show loading state while fetching data
  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0' }}>
        <Spin size="large" />
      </div>
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div>
        <Title level={2}>
          <ExperimentOutlined style={{ marginRight: 8 }} />
          Test Approval Flow
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          Test your Lassare integration by sending a real approval request to your approvers.
        </Paragraph>
      </div>

        {/* No policies warning */}
        {policies.length === 0 && (
          <Alert
            type="warning"
            message="No Approval Policies Configured"
            description={
              <span>
                You need to create at least one approval policy before testing.
                <Button
                  type="link"
                  onClick={() => router.push(`/projects/${projectId}/policies`)}
                >
                  Configure Policies →
                </Button>
              </span>
            }
            showIcon
          />
        )}

        {/* No API keys warning */}
        {apiKeys.length === 0 && (
          <Alert
            type="info"
            message="API Key Required"
            description={
              <span>
                You'll need an API key to test the approval flow. You can create one in{' '}
                <Button
                  type="link"
                  style={{ padding: 0 }}
                  onClick={() => router.push('/settings/api-keys')}
                >
                  API Keys settings
                </Button>
                {' '}or enter one manually below.
              </span>
            }
            showIcon
          />
        )}

        {/* Test Configuration */}
        <Card
          title={
            <Space>
              <PlayCircleOutlined />
              <span>Configure Test Request</span>
            </Space>
          }
        >
          <Form
            form={form}
            layout="vertical"
            onFinish={handleTest}
            onValuesChange={(changedValues) => {
              // Refresh payload preview when relevant fields change
              if ('title' in changedValues || 'description' in changedValues ||
                  'urgency' in changedValues || 'payload' in changedValues) {
                schedulePayloadPreview();
              }
            }}
            initialValues={{
              title: 'Test Approval Request',
              payload: JSON.stringify({ action: 'test', source: 'portal', timestamp: new Date().toISOString() }, null, 2),
            }}
          >
            {/* Test Method Selection */}
            <Form.Item
              label={
                <Space>
                  <CodeOutlined />
                  <span>Test Method</span>
                </Space>
              }
              extra="Choose how to execute the test. SDK methods validate that our official SDKs work correctly."
            >
              <Radio.Group
                value={testMethod}
                onChange={(e) => setTestMethod(e.target.value)}
                optionType="button"
                buttonStyle="solid"
              >
                <Radio.Button value="python_sdk">Python SDK</Radio.Button>
                <Radio.Button value="javascript_sdk">JavaScript SDK</Radio.Button>
              </Radio.Group>
            </Form.Item>

            <Divider style={{ margin: '16px 0' }} />

            {/* API Key Selection */}
            <Form.Item
              label={
                <Space>
                  <KeyOutlined />
                  <span>API Key</span>
                </Space>
              }
              required
              extra="Your API key authenticates the request with the Gateway"
            >
              {apiKeys.length > 0 && (
                <Select
                  placeholder="Select an API key (optional)"
                  value={selectedApiKeyId}
                  onChange={setSelectedApiKeyId}
                  style={{ marginBottom: 8 }}
                  allowClear
                  optionLabelProp="label"
                >
                  {apiKeys.map((key) => (
                    <Select.Option
                      key={key.keyId}
                      value={key.keyId}
                      label={`${key.name} (${key.keyPrefix}...)`}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span style={{ fontWeight: 500 }}>{key.name}</span>
                        <Text type="secondary" code style={{ fontSize: 12 }}>
                          {key.keyPrefix}...
                        </Text>
                        <EnvironmentBadge environmentId={key.environment as any} />
                      </div>
                    </Select.Option>
                  ))}
                </Select>
              )}
              <Input.Password
                placeholder="Enter your API key (lsk_...)"
                value={manualApiKey}
                onChange={(e) => setManualApiKey(e.target.value)}
              />
              <Text type="secondary" style={{ fontSize: 12 }}>
                {apiKeys.length > 0
                  ? 'Select a key above as reference, then enter the full key value (not stored for security)'
                  : 'Enter your API key. Create one in Settings → API Keys if needed.'
                }
              </Text>
            </Form.Item>

            {/* Policy Selection */}
            <Form.Item
              name="policyId"
              label="Approval Policy"
              extra="Select which approval policy to use for routing this request"
            >
              <Select
                placeholder="Select a policy"
                allowClear={policies.some(p => p.isDefault)}
                disabled={policies.length === 0}
                onChange={(value) => setSelectedPolicyId(value || null)}
              >
                {/* Only show "Unspecified" option if a default policy exists */}
                {policies.some(p => p.isDefault) && (
                  <Select.Option key="__default__" value={null}>
                    <Space>
                      <span style={{ fontStyle: 'italic', color: '#8c8c8c' }}>Unspecified (use default policy)</span>
                      <Tag color="green">Simplified Code</Tag>
                    </Space>
                  </Select.Option>
                )}
                {policies.map((policy) => (
                  <Select.Option key={policy.policyId} value={policy.policyId}>
                    <Space>
                      <span>{policy.displayName}</span>
                      {policy.isDefault && <Tag color="blue">Default</Tag>}
                      <Tag>{policy.urgency}</Tag>
                    </Space>
                  </Select.Option>
                ))}
              </Select>
            </Form.Item>

            {/* Title */}
            <Form.Item
              name="title"
              label="Request Title"
              rules={[{ required: true, message: 'Please enter a title' }]}
              extra="This title will appear in notifications sent to approvers"
            >
              <Input placeholder="e.g., Deploy to production" />
            </Form.Item>

            {/* Description */}
            <Form.Item
              name="description"
              label="Description (Optional)"
              extra="Additional context for approvers"
            >
              <TextArea
                placeholder="Describe what this approval is for..."
                rows={2}
              />
            </Form.Item>

            {/* Advanced Options - Moved before webhook preview */}
            <Collapse
              items={[
                {
                  key: 'advanced',
                  label: (
                    <Space>
                      <Text strong style={{ color: '#1890ff' }}>Advanced Options</Text>
                      <Text type="secondary" style={{ fontSize: '12px' }}>(Urgency, context payload, decision callback)</Text>
                    </Space>
                  ),
                  children: (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                      {/* Urgency Override */}
                      <Form.Item
                        name="urgency"
                        label="Urgency Override"
                        extra="Override the policy's default urgency level"
                        style={{ marginBottom: 0 }}
                      >
                        <Select placeholder="Use policy default" allowClear>
                          <Select.Option value="critical">
                            <Tag color="red">Critical</Tag> - Immediate attention required
                          </Select.Option>
                          <Select.Option value="standard">
                            <Tag color="blue">Standard</Tag> - Normal priority
                          </Select.Option>
                          <Select.Option value="extended">
                            <Tag color="default">Extended</Tag> - Can wait longer
                          </Select.Option>
                        </Select>
                      </Form.Item>

                      {/* Decision Callback */}
                      <Form.Item
                        name="testAgentCallback"
                        valuePropName="checked"
                        extra="Notify a URL when a decision is made (for external systems or workflows)"
                        style={{ marginBottom: 0 }}
                      >
                        <Checkbox>Enable Decision Callback</Checkbox>
                      </Form.Item>

                      {/* Decision Callback fields - shown when enabled */}
                      <Form.Item noStyle shouldUpdate={(prev, curr) => prev.testAgentCallback !== curr.testAgentCallback}>
                        {({ getFieldValue }) =>
                          getFieldValue('testAgentCallback') ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', marginLeft: '24px' }}>
                              <Form.Item
                                name="callbackUrl"
                                label="Callback URL"
                                extra="Use webhook.site or ngrok for testing"
                                rules={[{ type: 'url', message: 'Must be valid HTTPS URL' }]}
                                style={{ marginBottom: 0 }}
                              >
                                <Input placeholder="https://webhook.site/your-uuid" />
                              </Form.Item>
                              <Form.Item
                                name="callbackSecret"
                                label="Callback Secret"
                                extra="Optional HMAC secret for signature verification"
                                style={{ marginBottom: 0 }}
                              >
                                <Input.Password placeholder="your-secret-123" />
                              </Form.Item>
                            </div>
                          ) : null
                        }
                      </Form.Item>

                      {/* Context Payload - Only show when relevant (System Approver or Decision Callback) */}
                      <Form.Item noStyle shouldUpdate={(prev, curr) => prev.testAgentCallback !== curr.testAgentCallback}>
                        {({ getFieldValue }) => {
                          const hasSystemApprover = policies.find(p => p.policyId === selectedPolicyId)?.hasSystemApprover;
                          const testCallback = getFieldValue('testAgentCallback');
                          if (!hasSystemApprover && !testCallback) return null;

                          const extraText = hasSystemApprover
                            ? 'JSON data sent to webhook approvers and included in decision callbacks'
                            : 'JSON data included in decision callback response';

                          return (
                            <>
                              <Form.Item
                                extra={extraText}
                                style={{ marginBottom: 0 }}
                              >
                                <Checkbox
                                  checked={includeCustomMetadata}
                                  onChange={(e) => {
                                    setIncludeCustomMetadata(e.target.checked);
                                    schedulePayloadPreview();
                                  }}
                                >
                                  Include Context Payload
                                </Checkbox>
                              </Form.Item>

                              {includeCustomMetadata && (
                                <Form.Item
                                  name="payload"
                                  rules={[
                                    {
                                      validator: async (_, value) => {
                                        if (value) {
                                          try {
                                            JSON.parse(value);
                                          } catch {
                                            throw new Error('Invalid JSON');
                                          }
                                        }
                                      },
                                    },
                                  ]}
                                  style={{ marginBottom: 0, marginLeft: '24px' }}
                                >
                                  <TextArea
                                    placeholder='{"trackingId": "xyz", "environment": "staging"}'
                                    rows={3}
                                    style={{ fontFamily: 'monospace', fontSize: '12px' }}
                                  />
                                </Form.Item>
                              )}
                            </>
                          );
                        }}
                      </Form.Item>
                    </div>
                  ),
                },
              ]}
            />

            {/* Webhook Payload Preview - Only show if selected policy has System Approver */}
            {selectedPolicyId && policies.find(p => p.policyId === selectedPolicyId)?.hasSystemApprover && (
              <Alert
                type="info"
                icon={<ApiOutlined />}
                message={
                  <Space>
                    <span>System Approver Webhook Payload</span>
                    <Button
                      type="link"
                      size="small"
                      onClick={schedulePayloadPreview}
                      loading={payloadPreviewLoading}
                      style={{ padding: 0, height: 'auto' }}
                    >
                      Refresh
                    </Button>
                  </Space>
                }
                description={
                  <Space direction="vertical" style={{ width: '100%' }} size="small">
                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      This policy routes to a System Approver. Your webhook will receive an HTTP POST with this payload:
                    </Text>
                    {payloadPreviewLoading ? (
                      <div style={{ textAlign: 'center', padding: '20px' }}>
                        <Spin size="small" />
                        <Text type="secondary" style={{ marginLeft: 8 }}>Loading preview...</Text>
                      </div>
                    ) : payloadPreview ? (
                      <pre style={{
                        background: '#f6f8fa',
                        padding: '12px',
                        borderRadius: '4px',
                        fontSize: '11px',
                        fontFamily: 'monospace',
                        margin: 0,
                        maxHeight: '280px',
                        overflow: 'auto'
                      }}>
                        {JSON.stringify(payloadPreview.payload, null, 2)}
                      </pre>
                    ) : (
                      <Text type="secondary">Fill in the form fields above to see the payload preview.</Text>
                    )}
                    <Text type="secondary" style={{ fontSize: '11px' }}>
                      <strong>Note:</strong> Send decisions back to the callback URL with HMAC signature in X-Lassare-Signature header.
                    </Text>
                  </Space>
                }
                style={{ marginTop: 24, marginBottom: 24 }}
              />
            )}

            {/* Submit Button - Added margin-top for spacing */}
            <Form.Item style={{ marginTop: '32px' }}>
              <Button
                type="primary"
                htmlType="submit"
                icon={<PlayCircleOutlined />}
                loading={testing}
                size="large"
                disabled={!manualApiKey}
              >
                {testing ? 'Sending Test Request...' : 'Send Test Request'}
              </Button>
            </Form.Item>
          </Form>
        </Card>

        {/* Test Result */}
        {testResult && (
          <div ref={testResultRef}>
          <Card
            title={
              <Space>
                {testResult.success ? (
                  <CheckCircleOutlined style={{ color: '#52c41a' }} />
                ) : (
                  <CloseCircleOutlined style={{ color: '#ff4d4f' }} />
                )}
                <span>Test Result</span>
              </Space>
            }
            styles={{ body: { paddingTop: 12, paddingBottom: 12 } }}
          >
            {testResult.success ? (
              <Result
                status="success"
                title="Test Request Sent Successfully!"
                subTitle="Your approval request has been created and notifications sent to approvers."
              >
                <div style={{ textAlign: 'left', maxWidth: 480, margin: '0 auto' }}>
                  <Card size="small" style={{ marginBottom: 16 }}>
                    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <Text type="secondary">Request ID</Text>
                        <Text code copyable={{ text: testResult.requestId }}>{testResult.requestId}</Text>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <Text type="secondary">Status</Text>
                        {liveStatus?.status === 'pending' ? (
                          <Space>
                            <Spin size="small" />
                            <Tag color="processing">Waiting for approval...</Tag>
                          </Space>
                        ) : liveStatus?.status === 'approved' ? (
                          <Tag color="success">Approved</Tag>
                        ) : liveStatus?.status === 'rejected' ? (
                          <Tag color="error">Rejected</Tag>
                        ) : liveStatus?.status === 'expired' ? (
                          <Tag color="default">Expired</Tag>
                        ) : (
                          <Tag color="processing">{testResult.status}</Tag>
                        )}
                      </div>
                      {liveStatus?.decidedBy && (
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <Text type="secondary">Decided By</Text>
                          <Text>{liveStatus.decidedBy}</Text>
                        </div>
                      )}
                      {liveStatus?.comment && (
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <Text type="secondary">Comment</Text>
                          <Text>{liveStatus.comment}</Text>
                        </div>
                      )}
                      {testResult.assignees && testResult.assignees.length > 0 && (
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                          <Text type="secondary">Notified</Text>
                          <Space wrap style={{ justifyContent: 'flex-end' }}>
                            {testResult.assignees.map((a, i) => (
                              <Tag key={i} color={a.startsWith('Webhook:') ? 'purple' : 'blue'}>
                                {a}
                              </Tag>
                            ))}
                          </Space>
                        </div>
                      )}
                    </Space>
                  </Card>
                  {/* Agent blocking indicator */}
                  {liveStatus?.status === 'pending' && (
                    <Alert
                      type="warning"
                      icon={<Spin size="small" />}
                      message="Your agent code would be blocked here"
                      description={
                        <span>
                          When using the SDK, <code>pause_for_human()</code> blocks execution until a human approves, rejects, or the request expires.
                          Approve or reject this request to see the status update in real-time.
                        </span>
                      }
                      style={{ textAlign: 'left', marginBottom: 16 }}
                    />
                  )}

                  {liveStatus?.status === 'approved' && (
                    <Alert
                      type="success"
                      message="Decision received - Agent code would continue"
                      description={`Approved by ${liveStatus.decidedBy || 'approver'}. In your agent code, execution would resume after pause_for_human() returns.`}
                      showIcon
                      style={{ textAlign: 'left', marginBottom: 16 }}
                    />
                  )}

                  {liveStatus?.status === 'rejected' && (
                    <Alert
                      type="error"
                      message="Decision received - Agent code would handle rejection"
                      description={`Rejected${liveStatus.comment ? `: ${liveStatus.comment}` : ''}. In your agent code, you would handle this rejection appropriately.`}
                      showIcon
                      style={{ textAlign: 'left', marginBottom: 16 }}
                    />
                  )}

                  {liveStatus?.status === 'expired' && (
                    <Alert
                      type="warning"
                      message="Request expired - Agent code would handle timeout"
                      description="The request expired without a decision. In your agent code, you would handle this timeout case."
                      showIcon
                      style={{ textAlign: 'left', marginBottom: 16 }}
                    />
                  )}

                  {/* Notification info */}
                  {liveStatus?.status === 'pending' && (
                    <Alert
                      type="info"
                      message={(() => {
                        const assignees = testResult.assignees || [];
                        const hasWebhook = assignees.some(a => a.startsWith('Webhook:'));
                        const hasSlack = assignees.some(a => a.includes('@') === false && a.startsWith('Webhook:') === false);
                        const hasEmail = assignees.some(a => a.includes('@'));

                        if (hasWebhook && !hasSlack && !hasEmail) {
                          return "Approval notifications have been sent to configured webhooks";
                        } else if (hasSlack && !hasEmail && !hasWebhook) {
                          return "Check your Slack for the approval notification";
                        } else if (hasEmail && !hasSlack && !hasWebhook) {
                          return "Check your email for the approval notification";
                        } else if (hasSlack && hasEmail && !hasWebhook) {
                          return "Check your Slack and email for the approval notification";
                        } else if (hasWebhook && hasSlack && !hasEmail) {
                          return "Approval notifications sent to webhooks and Slack";
                        } else if (hasWebhook && hasEmail && !hasSlack) {
                          return "Approval notifications sent to webhooks and email";
                        } else if (hasWebhook && hasSlack && hasEmail) {
                          return "Approval notifications sent to webhooks, Slack, and email";
                        } else {
                          return "Approval notifications have been sent to configured approvers";
                        }
                      })()}
                      showIcon
                      style={{ textAlign: 'left' }}
                    />
                  )}
                </div>
              </Result>
            ) : (
              <Result
                status="error"
                title="Test Request Failed"
                subTitle={
                  <div style={{ whiteSpace: 'pre-wrap', textAlign: 'center' }}>
                    {testResult.error}
                  </div>
                }
              >
                {/* Only show troubleshooting for real errors, not for "not implemented" messages */}
                {testMethod !== 'javascript_sdk' && (
                  <div style={{ textAlign: 'left', maxWidth: 480, margin: '0 auto' }}>
                    <Card size="small" title="Troubleshooting" style={{ marginBottom: 0 }}>
                      <Space direction="vertical" size="small" style={{ width: '100%' }}>
                        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                          <Text type="secondary" style={{ minWidth: 20 }}>•</Text>
                          <Text>Verify your API key is correct and not expired</Text>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                          <Text type="secondary" style={{ minWidth: 20 }}>•</Text>
                          <Text>Check that approvers are configured in the policy</Text>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                          <Text type="secondary" style={{ minWidth: 20 }}>•</Text>
                          <Text>Ensure the project exists and you have access</Text>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                          <Text type="secondary" style={{ minWidth: 20 }}>•</Text>
                          <Text>Try again - the Gateway may be temporarily unavailable</Text>
                        </div>
                      </Space>
                    </Card>
                  </div>
                )}
              </Result>
            )}
          </Card>
          </div>
        )}

        {/* System Approver Callback Test - Show only if test succeeded and has webhook approvers */}
        {testResult?.success && testResult.webhookApprovers && testResult.webhookApprovers.length > 0 && (
          <Card
            title={
              <Space>
                <ApiOutlined style={{ color: '#722ed1' }} />
                <span>Test System Approver Callback</span>
              </Space>
            }
          >
            <Alert
              type="info"
              message="Your external system received this request and needs to send a decision back"
              description={
                <span>
                  Webhook approver{testResult.webhookApprovers.length > 1 ? 's' : ''} notified:{' '}
                  {testResult.webhookApprovers.map(w => w.displayName).join(', ')}
                </span>
              }
              style={{ marginBottom: 16 }}
            />

            {/* Show curl command for each webhook */}
            <Collapse
              ghost
              items={[
                {
                  key: 'curl',
                  label: (
                    <Space>
                      <CodeOutlined />
                      <Text strong>Example: How your system should respond</Text>
                    </Space>
                  ),
                  children: (
                    <Space direction="vertical" style={{ width: '100%' }}>
                      {testResult.webhookApprovers.map((webhook) => (
                        <div key={webhook.webhookId}>
                          {testResult.webhookApprovers!.length > 1 && (
                            <Text strong style={{ display: 'block', marginBottom: 8 }}>
                              {webhook.displayName}:
                            </Text>
                          )}
                          <pre style={{
                            background: '#f6f8fa',
                            padding: 12,
                            borderRadius: 4,
                            fontSize: 11,
                            overflow: 'auto',
                            margin: 0,
                          }}>
{`# POST decision to Lassare Gateway
curl -X POST "https://api.lassare.com/v1/webhooks/decisions/${webhook.webhookId}" \\
  -H "Content-Type: application/json" \\
  -H "X-Lassare-Signature: t=<timestamp>,v1=<hmac_signature>" \\
  -d '{
    "request_id": "${testResult.requestId}",
    "decision": "approved",
    "decided_by": "ServiceNow Automation",
    "reason": "Auto-approved by policy"
  }'

# HMAC Signature: sha256(timestamp + "." + request_body, your_webhook_secret)
# See docs: https://docs.lassare.com/guides/system-approvers`}
                          </pre>
                          <Button
                            size="small"
                            icon={<CopyOutlined />}
                            style={{ marginTop: 8 }}
                            onClick={() => {
                              const cmd = `curl -X POST "https://api.lassare.com/v1/webhooks/decisions/${webhook.webhookId}" -H "Content-Type: application/json" -H "X-Lassare-Signature: t=<timestamp>,v1=<hmac_signature>" -d '{"request_id": "${testResult.requestId}", "decision": "approved", "decided_by": "ServiceNow Automation", "reason": "Auto-approved by policy"}'`;
                              navigator.clipboard.writeText(cmd);
                              message.success('Copied curl command!');
                            }}
                          >
                            Copy curl
                          </Button>
                        </div>
                      ))}
                    </Space>
                  ),
                },
              ]}
              style={{ marginBottom: 16 }}
            />

            <Divider style={{ margin: '16px 0' }} />
            <Text strong style={{ display: 'block', marginBottom: 16 }}>Or use this form to test (we'll sign it for you):</Text>

            <Form
              form={webhookCallbackForm}
              layout="vertical"
              onFinish={handleWebhookCallback}
              initialValues={{ decision: 'approved' }}
            >
              <Form.Item
                name="decision"
                label="Decision"
                rules={[{ required: true, message: 'Please select a decision' }]}
              >
                <Radio.Group>
                  <Radio value="approved">Approve</Radio>
                  <Radio value="rejected">Reject</Radio>
                </Radio.Group>
              </Form.Item>

              <Form.Item
                name="decidedBy"
                label="Decided By"
                rules={[{ required: true, message: 'Please enter who made the decision' }]}
              >
                <Input placeholder="ServiceNow Automation" />
              </Form.Item>

              <Form.Item name="reason" label="Reason (required for rejection)">
                <TextArea rows={2} placeholder="Auto-approved by policy" />
              </Form.Item>

              <Form.Item>
                <Button
                  type="primary"
                  htmlType="submit"
                  icon={<ApiOutlined />}
                  loading={webhookCallbackLoading}
                >
                  {webhookCallbackLoading ? 'Sending...' : 'Send Test Callback'}
                </Button>
              </Form.Item>
            </Form>

            {webhookCallbackResult && (
              <Alert
                type={webhookCallbackResult.success ? 'success' : 'error'}
                message={webhookCallbackResult.success ? 'Callback Test Successful' : 'Callback Test Failed'}
                description={webhookCallbackResult.message}
                showIcon
                style={{ marginTop: 16 }}
              />
            )}
          </Card>
        )}

        {/* Code Snippets - Show on both success and failure */}
        {testResult && testResult.codeSnippets && testResult.codeSnippets.length > 0 && (
          <Card
            key={`code-snippets-${testMethod}`}
            title={
              <Space>
                <CodeOutlined />
                <span>Integration Code</span>
              </Space>
            }
          >
            <Paragraph type="secondary" style={{ marginBottom: 16 }}>
              Use these code snippets to integrate Lassare into your application.
              Replace <code>your_api_key_here</code> with your actual API key.
            </Paragraph>

            <Tabs defaultActiveKey={getDefaultTabKey(testMethod)}>
              {testResult.codeSnippets.map((snippet, index) => (
                <TabPane tab={snippet.label} key={`${snippet.language}-${index}`}>
                  <div style={{ position: 'relative' }}>
                    <Tooltip title="Copy to clipboard">
                      <Button
                        icon={<CopyOutlined />}
                        size="small"
                        style={{
                          position: 'absolute',
                          top: 8,
                          right: 8,
                          zIndex: 1,
                        }}
                        onClick={() => copyToClipboard(snippet.code)}
                      >
                        Copy
                      </Button>
                    </Tooltip>
                    <pre
                      style={{
                        background: '#1e1e1e',
                        color: '#d4d4d4',
                        padding: '16px',
                        borderRadius: '6px',
                        overflow: 'auto',
                        maxHeight: '500px',
                        fontSize: '13px',
                        lineHeight: '1.5',
                        fontFamily: "'SF Mono', 'Monaco', 'Inconsolata', 'Roboto Mono', monospace",
                      }}
                    >
                      <code>{snippet.code}</code>
                    </pre>
                  </div>
                </TabPane>
              ))}
            </Tabs>
          </Card>
        )}

        {/* Help Section */}
        <Card style={{ background: '#f6f8fa' }}>
          <Space direction="vertical" size="small">
            <Space>
              <ExperimentOutlined style={{ color: '#1890ff', fontSize: '16px' }} />
              <Text strong>How It Works</Text>
            </Space>
            <Paragraph type="secondary" style={{ marginBottom: 0 }}>
              Test the complete Lassare approval workflow before going live.
            </Paragraph>
            <ul style={{ paddingLeft: '20px', marginBottom: 0 }}>
              <li>
                <Text type="secondary">
                  <strong>Configure Request:</strong> Select an approval policy and customize the test request
                  parameters (title, description, payload).
                </Text>
              </li>
              <li>
                <Text type="secondary">
                  <strong>Send Test:</strong> Click "Send Test Request" to submit a real approval request
                  to the Lassare Gateway.
                </Text>
              </li>
              <li>
                <Text type="secondary">
                  <strong>Receive Notifications:</strong> Approvers configured in the selected policy will
                  receive notifications via their configured channels (email, Slack, or webhook).
                </Text>
              </li>
              <li>
                <Text type="secondary">
                  <strong>Approve/Reject:</strong> Approvers can approve or reject the request via the
                  notification or approval link.
                </Text>
              </li>
              <li>
                <Text type="secondary">
                  <strong>Integrate:</strong> Use the generated code snippets to add Lassare to your
                  application. The flow is identical to what your AI agents will use in production.
                </Text>
              </li>
            </ul>
          </Space>
        </Card>
    </Space>
  );
}
