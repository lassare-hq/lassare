/**
 * SlackCompanySetup Component
 *
 * Reusable component for company-level Slack workspace configuration.
 * Used in:
 * - Settings → Company page (full settings experience)
 * - Agent Setup page (inline setup for admins when Slack not configured)
 *
 * Props:
 * - compact: boolean - Minimal UI for inline use (hides detailed instructions)
 * - onConfigured: () => void - Callback when Slack is successfully configured
 * - showRemove: boolean - Whether to show remove button (default: true in full mode)
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Form,
  Input,
  Button,
  Space,
  Alert,
  Divider,
  Popconfirm,
  Typography,
} from 'antd';
import { App } from 'antd';
import {
  SlackOutlined,
  SendOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  DeleteOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons';
import { apiClient } from '@/services/api-client';

const { Text, Paragraph } = Typography;

export interface SlackConfig {
  workspaceId: string | null;
  configured: boolean;
  appInstalled: boolean;
}

interface SlackCompanySetupProps {
  companyId: string;
  canEdit: boolean;
  compact?: boolean;
  showRemove?: boolean;
  onConfigured?: () => void;
  onRemoved?: () => void;
}

export default function SlackCompanySetup({
  companyId,
  canEdit,
  compact = false,
  showRemove = true,
  onConfigured,
  onRemoved,
}: SlackCompanySetupProps) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [slackConfig, setSlackConfig] = useState<SlackConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [approversCount, setApproversCount] = useState<number>(0);
  const [installUrl, setInstallUrl] = useState<string | null>(null);
  const [installUrlLoading, setInstallUrlLoading] = useState(false);

  useEffect(() => {
    fetchSlackConfig();
  }, []);

  const fetchSlackConfig = async () => {
    setLoading(true);
    try {
      const response = await apiClient.get('/companies/me/slack');
      setSlackConfig(response.data);
      form.setFieldsValue({
        workspaceId: response.data.workspaceId || '',
      });

      // If Slack is configured, fetch count of approvers with Slack channels
      if (response.data.configured) {
        fetchApproversCount();
      }
    } catch (error) {
      console.error('Failed to fetch Slack config:', error);
      setSlackConfig({ workspaceId: null, configured: false, appInstalled: false });
    } finally {
      setLoading(false);
    }
  };

  const handleAddToSlack = async () => {
    setInstallUrlLoading(true);
    try {
      const response = await apiClient.get(`/companies/${companyId}/slack/install-url`, {
        params: { redirect_origin: window.location.origin },
      });
      const url = response.data.installUrl;
      // Navigate in same window so OAuth redirect works
      window.location.href = url;
    } catch (error: any) {
      console.error('Failed to get Slack install URL:', error);
      message.error(error?.response?.data?.message || error?.message || 'Failed to start Slack installation');
      setInstallUrlLoading(false);
    }
  };

  const fetchApproversCount = async () => {
    try {
      const response = await apiClient.get('/approvers');
      const approvers = response.data.approvers || [];
      const count = approvers.filter((a: any) =>
        a.channels?.some((c: any) => c.channelType === 'slack_user' || c.channelType === 'slack_channel')
      ).length;
      setApproversCount(count);
    } catch (error) {
      console.error('Failed to fetch approvers for Slack count:', error);
    }
  };

  const handleSave = async (values: { workspaceId: string }) => {
    if (!companyId) return;

    // Validate workspace ID format
    if (!values.workspaceId.match(/^T[A-Z0-9]+$/)) {
      message.error('Invalid workspace ID format. Must start with T followed by uppercase letters/numbers.');
      return;
    }

    setSaving(true);
    try {
      await apiClient.put(`/companies/${companyId}/slack`, {
        workspaceId: values.workspaceId,
      });
      message.success('Slack configuration saved successfully');
      await fetchSlackConfig();
      setTestResult(null);
      onConfigured?.();
    } catch (error: any) {
      console.error('Failed to save Slack config:', error);
      const errorData = error.response?.data || error;

      // Handle specific error for Slack app not installed
      if (errorData?.error === 'slack_app_not_installed') {
        message.error(
          errorData.message || 'Lassare app is not installed in this workspace. Please install it first.',
          8
        );
      } else {
        message.error(errorData?.message || 'Failed to save Slack configuration');
      }
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);

    try {
      const response = await apiClient.post('/companies/me/slack/test');
      setTestResult({
        success: response.data.success,
        message: response.data.message,
      });
      if (response.data.success) {
        message.success('Slack connection test successful');
      } else {
        message.warning(response.data.message);
      }
    } catch (error: any) {
      const errorMessage = error.response?.data?.message || error.message || 'Failed to test Slack connection';
      setTestResult({
        success: false,
        message: errorMessage,
      });
      message.error(errorMessage);
    } finally {
      setTesting(false);
    }
  };

  const handleRemove = async () => {
    if (!companyId) return;

    setRemoving(true);
    try {
      const response = await apiClient.delete(`/companies/${companyId}/slack`);

      const affectedCount = response.data?.affectedApproversCount || 0;
      if (affectedCount > 0) {
        message.warning(
          `Slack configuration removed. ${affectedCount} approver(s) have Slack channels that will no longer receive notifications.`,
          5
        );
      } else {
        message.success('Slack configuration removed successfully');
      }

      form.resetFields();
      await fetchSlackConfig();
      setTestResult(null);
      onRemoved?.();
    } catch (error: any) {
      console.error('Failed to remove Slack config:', error);
      message.error(error.response?.data?.message || error.message || 'Failed to remove Slack configuration');
    } finally {
      setRemoving(false);
    }
  };

  if (loading) {
    return <Text type="secondary">Loading Slack configuration...</Text>;
  }

  // Compact mode: Just the essentials for inline use
  if (compact) {
    return (
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        {!slackConfig?.configured ? (
          <div>
            <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
              Connect your Slack workspace to receive AI agent questions via DM.
            </Text>
            <button
              onClick={handleAddToSlack}
              disabled={installUrlLoading}
              style={{
                background: 'none',
                border: 'none',
                padding: 0,
                cursor: installUrlLoading ? 'wait' : 'pointer',
                opacity: installUrlLoading ? 0.6 : 1,
              }}
            >
              <img
                alt="Add to Slack"
                height="40"
                width="139"
                src="https://platform.slack-edge.com/img/add_to_slack.png"
                srcSet="https://platform.slack-edge.com/img/add_to_slack.png 1x, https://platform.slack-edge.com/img/add_to_slack@2x.png 2x"
              />
            </button>
          </div>
        ) : (
          <Alert
            type="success"
            showIcon
            icon={<CheckCircleOutlined />}
            message="Slack Connected"
            description={`Workspace ${slackConfig.workspaceId} is configured.`}
          />
        )}
      </Space>
    );
  }

  // Full mode: Complete settings experience
  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {!canEdit && (
        <Alert
          message="View Only"
          description="Only company admins can configure Slack integration."
          type="info"
          showIcon
          style={{ marginBottom: 8 }}
        />
      )}

      <Alert
        message="Company-Level Slack Integration"
        description={
          process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true'
            ? "Configure your Slack workspace so the ask tool can send DMs to your team."
            : "Configure your Slack workspace here. Project notification settings can then use Slack approvers to send approval requests to your team."
        }
        type="info"
        showIcon
        icon={<InfoCircleOutlined />}
      />

      <Form
        form={form}
        layout="vertical"
        onFinish={handleSave}
        disabled={saving || !canEdit}
      >
        <Form.Item
          label="Slack Workspace ID"
          name="workspaceId"
          help="Your Slack workspace ID (starts with T). Find it in Slack workspace settings or use the Slack API."
          rules={canEdit ? [
            { required: true, message: 'Please enter your Slack workspace ID' },
            {
              pattern: /^T[A-Z0-9]+$/,
              message: 'Invalid format - must start with T followed by uppercase letters/numbers',
            },
          ] : []}
        >
          <Input
            placeholder="TXXXXXXXXXX"
            prefix={<SlackOutlined />}
            size="large"
            disabled={!canEdit}
            onChange={(e) => {
              const value = e.target.value.toUpperCase();
              form.setFieldsValue({ workspaceId: value });
            }}
          />
        </Form.Item>

        <Paragraph type="secondary" style={{ marginBottom: 16 }}>
          <strong>How to find your Workspace ID:</strong>
          <ul style={{ marginTop: 8 }}>
            <li>Go to your Slack workspace settings</li>
            <li>Navigate to "About this workspace"</li>
            <li>The Workspace ID starts with "T" (e.g., T1234567890)</li>
            <li>Or use the Slack API to retrieve it programmatically</li>
          </ul>
        </Paragraph>

        {canEdit && (
          <Form.Item>
            <Space>
              <Button type="primary" htmlType="submit" loading={saving} size="large">
                Save Slack Configuration
              </Button>
              {showRemove && slackConfig?.configured && (
                <Popconfirm
                  title="Remove Slack Configuration"
                  description={
                    approversCount > 0
                      ? `Are you sure? ${approversCount} approver(s) have Slack channels and will no longer receive notifications.`
                      : "Are you sure you want to remove your Slack configuration?"
                  }
                  onConfirm={handleRemove}
                  okText="Remove"
                  cancelText="Cancel"
                  okButtonProps={{ danger: true }}
                >
                  <Button
                    danger
                    icon={<DeleteOutlined />}
                    loading={removing}
                    size="large"
                  >
                    Remove Slack
                  </Button>
                </Popconfirm>
              )}
            </Space>
          </Form.Item>
        )}
      </Form>

      <Divider>Test Connection</Divider>

      <Space direction="vertical" style={{ width: '100%' }}>
        <Button
          icon={<SendOutlined />}
          onClick={handleTest}
          loading={testing}
          disabled={!slackConfig?.configured}
          size="large"
        >
          Test Slack Connection
        </Button>

        {!slackConfig?.configured && (
          <Text type="secondary">
            Save a workspace ID to enable connection testing
          </Text>
        )}

        {testResult && (
          <Alert
            message={testResult.success ? 'Connection Test Successful' : 'Connection Test Failed'}
            description={testResult.message}
            type={testResult.success ? 'success' : 'error'}
            showIcon
            icon={testResult.success ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
            style={{ marginTop: 8 }}
          />
        )}
      </Space>

      <Divider />

      {slackConfig?.configured ? (
        <Alert
          message="Slack Connected"
          description={
            process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true' ? (
              <p>Your Slack workspace is configured. Team members can now verify their Slack connection to receive AI agent questions via DM.</p>
            ) : (
              <div>
                <p>Your Slack workspace is configured. You can now:</p>
                <ol style={{ marginTop: 8, paddingLeft: 20 }}>
                  <li>Use the <strong>ask</strong> tool to receive AI agent questions via Slack DM</li>
                  <li>Set up approval workflows with Slack notifications (optional)</li>
                  <li>Add team members as approvers in <strong>Settings → Approvers</strong></li>
                </ol>
              </div>
            )
          }
          type="success"
          showIcon
        />
      ) : (
        <Alert
          message="Connect Your Slack Workspace"
          description={
            <div>
              <p>Install the Lassare app in your Slack workspace. Your workspace will be connected automatically.</p>
              <div style={{ marginTop: 12 }}>
                <button
                  onClick={handleAddToSlack}
                  disabled={installUrlLoading}
                  style={{
                    background: 'none',
                    border: 'none',
                    padding: 0,
                    cursor: installUrlLoading ? 'wait' : 'pointer',
                    opacity: installUrlLoading ? 0.6 : 1,
                  }}
                >
                  <img
                    alt="Add to Slack"
                    height="40"
                    width="139"
                    src="https://platform.slack-edge.com/img/add_to_slack.png"
                    srcSet="https://platform.slack-edge.com/img/add_to_slack.png 1x, https://platform.slack-edge.com/img/add_to_slack@2x.png 2x"
                  />
                </button>
              </div>
            </div>
          }
          type="info"
          showIcon
        />
      )}
    </Space>
  );
}
