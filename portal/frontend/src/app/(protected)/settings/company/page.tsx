'use client';

/**
 * Company Settings Page
 *
 * Allows admins to update company name, view account status,
 * and configure company-level Slack integration.
 *
 * Uses:
 * - GET /v1/companies/me - Company details
 * - PUT /v1/companies/{id} - Update company name
 * - GET /v1/companies/me/slack - Slack configuration
 * - PUT /v1/companies/{id}/slack - Update Slack config
 * - POST /v1/companies/me/slack/test - Test Slack connection
 */

import React, { useEffect, useState } from 'react';
import { App, Card, Form, Input, Button, Space, Typography, Descriptions, Tag, Spin, Alert, Divider, Popconfirm, Select, Switch, Modal } from 'antd';
import { TeamOutlined, SlackOutlined, SendOutlined, CheckCircleOutlined, CloseCircleOutlined, InfoCircleOutlined, DeleteOutlined, GlobalOutlined, WindowsOutlined, CopyOutlined, MailOutlined, WarningOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import Link from 'next/link';
import TeamsIcon from '@/components/icons/TeamsIcon';
import { notifyClosureStatusChanged } from '@/components/PendingClosureBanner';
import api from '@/services/api-client';
import { useAuth } from '@/contexts/AuthContext';
import { getTimezoneOptions } from '@/utils/timezone';

const { Title, Text, Paragraph } = Typography;

interface CompanyData {
  companyId: string;
  companyName: string;
  status: string;
  timezone?: string;
  marketingConsent?: boolean;
  marketingEmail?: string;
  // Closure fields
  closureRequestedAt?: string;
  closureEffectiveAt?: string;
  daysUntilDeletion?: number;
}

interface SlackConfig {
  workspaceId: string | null;
  configured: boolean;
  appInstalled: boolean;
}

interface SlackAffectedApprovers {
  count: number;
  approverIds: string[];
}

// Microsoft Teams Integration
interface TeamsConfig {
  tenantId: string | null;
  tenantName: string | null;
  configured: boolean;
  appInstalled: boolean;
}

export default function CompanySettingsPage() {
  const { message, modal } = App.useApp();
  const [form] = Form.useForm();
  const [slackForm] = Form.useForm();
  const [teamsForm] = Form.useForm();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingSlack, setSavingSlack] = useState(false);
  const [testingSlack, setTestingSlack] = useState(false);
  const [company, setCompany] = useState<CompanyData | null>(null);
  const [slackConfig, setSlackConfig] = useState<SlackConfig | null>(null);
  const [slackTestResult, setSlackTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [removingSlack, setRemovingSlack] = useState(false);
  const [slackApproversCount, setSlackApproversCount] = useState<number>(0);
  const [slackInstallLoading, setSlackInstallLoading] = useState(false);

  // Microsoft Teams state
  const [teamsConfig, setTeamsConfig] = useState<TeamsConfig | null>(null);
  const [savingTeams, setSavingTeams] = useState(false);
  const [testingTeams, setTestingTeams] = useState(false);
  const [teamsTestResult, setTeamsTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [removingTeams, setRemovingTeams] = useState(false);
  const [teamsApproversCount, setTeamsApproversCount] = useState<number>(0);

  // Account closure state
  const [cancellingClosure, setCancellingClosure] = useState(false);

  const { isAdmin, isOwner, user } = useAuth();
  const canEdit = isAdmin();
  const canCloseAccount = isOwner();

  // Track marketing consent state for conditional email field
  const marketingConsent = Form.useWatch('marketingConsent', form);

  useEffect(() => {
    fetchCompanyData();
    fetchSlackConfig();
    fetchTeamsConfig();
  }, []);

  // Scroll to hash anchor after page loads (e.g., #close-account)
  useEffect(() => {
    if (typeof window !== 'undefined' && window.location.hash) {
      // Small delay to ensure DOM is rendered
      const timer = setTimeout(() => {
        const element = document.getElementById(window.location.hash.slice(1));
        if (element) {
          element.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }, 100);
      return () => clearTimeout(timer);
    }
  }, [loading]); // Re-run when loading completes

  const handleSlackInstall = async () => {
    if (!company?.companyId) return;
    setSlackInstallLoading(true);
    try {
      const response = await api.get(`/companies/${company.companyId}/slack/install-url`, {
        params: { redirect_origin: window.location.origin },
      });
      const url = response.data.installUrl;
      window.location.href = url;
    } catch (err: any) {
      console.error('Failed to get Slack install URL:', err);
      message.error(err?.response?.data?.message || 'Failed to start Slack installation');
      setSlackInstallLoading(false);
    }
  };

  const fetchCompanyData = async () => {
    setLoading(true);
    try {
      const response = await api.get('/companies/me');
      const data = response.data;

      const companyData: CompanyData = {
        companyId: data.companyId || data.company_id || '',
        companyName: data.companyName || data.company_name || '',
        status: data.status || 'active',
        timezone: data.timezone || 'UTC',
        marketingConsent: data.marketingConsent ?? false,
        marketingEmail: data.marketingEmail || '',
        // Closure fields
        closureRequestedAt: data.closureRequestedAt,
        closureEffectiveAt: data.closureEffectiveAt,
        daysUntilDeletion: data.daysUntilDeletion,
      };

      setCompany(companyData);
      form.setFieldsValue({
        companyName: companyData.companyName,
        timezone: companyData.timezone,
        marketingConsent: companyData.marketingConsent,
        marketingEmail: companyData.marketingEmail,
      });
    } catch (error) {
      console.error('Failed to fetch company data:', error);
      message.error('Failed to load company information');
    } finally {
      setLoading(false);
    }
  };

  const handleSave = async (values: { companyName: string; timezone: string; marketingConsent: boolean; marketingEmail: string }) => {
    if (!company) return;

    setSaving(true);
    try {
      await api.put(`/companies/${company.companyId}`, {
        companyName: values.companyName,
        timezone: values.timezone,
        marketingConsent: values.marketingConsent,
        // Only send email if consent is enabled
        marketingEmail: values.marketingConsent ? values.marketingEmail : '',
      });

      message.success('Company settings saved successfully');

      // Refresh data
      await fetchCompanyData();
    } catch (error: any) {
      console.error('Failed to update company:', error);
      if (error.response?.status === 409) {
        message.error('Conflict: Company was modified by another user. Please refresh and try again.');
      } else {
        message.error('Failed to update company name');
      }
    } finally {
      setSaving(false);
    }
  };

  const fetchSlackConfig = async () => {
    try {
      const response = await api.get('/companies/me/slack');
      setSlackConfig(response.data);
      slackForm.setFieldsValue({
        workspaceId: response.data.workspaceId || '',
      });

      // If Slack is configured, fetch count of approvers with Slack channels
      if (response.data.configured) {
        fetchSlackApproversCount();
      }
    } catch (error) {
      console.error('Failed to fetch Slack config:', error);
      // Slack config may not exist yet, which is fine
      setSlackConfig({ workspaceId: null, configured: false, appInstalled: false });
    }
  };

  // Fetch count of approvers with Slack channels for removal warning
  const fetchSlackApproversCount = async () => {
    try {
      const response = await api.get('/approvers');
      const approvers = response.data.approvers || [];
      const count = approvers.filter((a: any) =>
        a.channels?.some((c: any) => c.channelType === 'slack_user' || c.channelType === 'slack_channel')
      ).length;
      setSlackApproversCount(count);
    } catch (error) {
      console.error('Failed to fetch approvers for Slack count:', error);
    }
  };

  const handleSaveSlack = async (values: { workspaceId: string }) => {
    if (!company) return;

    // Validate workspace ID format
    if (!values.workspaceId.match(/^T[A-Z0-9]+$/)) {
      message.error('Invalid workspace ID format. Must start with T followed by uppercase letters/numbers.');
      return;
    }

    setSavingSlack(true);
    try {
      await api.put(`/companies/${company.companyId}/slack`, {
        workspaceId: values.workspaceId,
      });
      message.success('Slack configuration saved successfully');
      await fetchSlackConfig();
      setSlackTestResult(null);
    } catch (error: any) {
      console.error('Failed to save Slack config:', error);
      const errorData = error.response?.data;

      // Handle specific error for Slack app not installed
      if (errorData?.error === 'slack_app_not_installed') {
        message.error(
          errorData.message || 'Lassare app is not installed in this workspace. Please install it first.',
          8 // Show for 8 seconds since it's important
        );
      } else {
        message.error(errorData?.message || 'Failed to save Slack configuration');
      }
    } finally {
      setSavingSlack(false);
    }
  };

  const handleTestSlack = async () => {
    setTestingSlack(true);
    setSlackTestResult(null);

    try {
      const response = await api.post('/companies/me/slack/test');
      setSlackTestResult({
        success: response.data.success,
        message: response.data.message,
      });
      if (response.data.success) {
        message.success('Slack connection test successful');
      } else {
        message.warning(response.data.message);
      }
    } catch (error: any) {
      const errorMessage = error.response?.data?.message || 'Failed to test Slack connection';
      setSlackTestResult({
        success: false,
        message: errorMessage,
      });
      message.error(errorMessage);
    } finally {
      setTestingSlack(false);
    }
  };

  const validateWorkspaceId = (value: string): boolean => {
    return /^T[A-Z0-9]+$/.test(value);
  };

  const handleRemoveSlack = async () => {
    if (!company) return;

    setRemovingSlack(true);
    try {
      const response = await api.delete(`/companies/${company.companyId}/slack`);

      // Show affected approvers in success message
      const affectedCount = response.data?.affectedApproversCount || 0;
      if (affectedCount > 0) {
        message.warning(
          `Slack configuration removed. ${affectedCount} approver(s) have Slack channels that will no longer receive notifications.`,
          5
        );
      } else {
        message.success('Slack configuration removed successfully');
      }

      slackForm.resetFields();
      await fetchSlackConfig();
      setSlackTestResult(null);
    } catch (error: any) {
      console.error('Failed to remove Slack config:', error);
      message.error(error.response?.data?.message || 'Failed to remove Slack configuration');
    } finally {
      setRemovingSlack(false);
    }
  };

  // =========================================================================
  // Microsoft Teams Functions
  // =========================================================================

  const fetchTeamsConfig = async () => {
    try {
      const response = await api.get('/companies/me/teams');
      setTeamsConfig(response.data);
      teamsForm.setFieldsValue({
        tenantId: response.data.tenantId || '',
        tenantName: response.data.tenantName || '',
      });

      // If Teams is configured, fetch count of approvers with Teams channels
      if (response.data.configured) {
        fetchTeamsApproversCount();
      }
    } catch (error) {
      console.error('Failed to fetch Teams config:', error);
      // Teams config may not exist yet, which is fine
      setTeamsConfig({ tenantId: null, tenantName: null, configured: false, appInstalled: false });
    }
  };

  const fetchTeamsApproversCount = async () => {
    try {
      const response = await api.get('/approvers');
      const approvers = response.data.approvers || [];
      const count = approvers.filter((a: any) =>
        a.channels?.some((c: any) => c.channelType === 'teams_user' || c.channelType === 'teams_channel')
      ).length;
      setTeamsApproversCount(count);
    } catch (error) {
      console.error('Failed to fetch approvers for Teams count:', error);
    }
  };

  const handleSaveTeams = async (values: { tenantId: string; tenantName?: string }) => {
    if (!company) return;

    // Validate tenant ID format (GUID)
    const guidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    if (!guidPattern.test(values.tenantId)) {
      message.error('Invalid tenant ID format. Must be a valid GUID (e.g., 12345678-1234-1234-1234-123456789012).');
      return;
    }

    setSavingTeams(true);
    try {
      await api.put(`/companies/${company.companyId}/teams`, {
        tenantId: values.tenantId,
        tenantName: values.tenantName || null,
      });
      message.success('Microsoft Teams configuration saved successfully');
      await fetchTeamsConfig();
      setTeamsTestResult(null);
    } catch (error: any) {
      console.error('Failed to save Teams config:', error);
      const errorData = error.response?.data;
      message.error(errorData?.message || 'Failed to save Microsoft Teams configuration');
    } finally {
      setSavingTeams(false);
    }
  };

  const handleTestTeams = async () => {
    setTestingTeams(true);
    setTeamsTestResult(null);

    try {
      const response = await api.post('/companies/me/teams/test');
      setTeamsTestResult({
        success: response.data.success,
        message: response.data.message,
      });
      if (response.data.success) {
        message.success('Microsoft Teams connection test successful');
      } else {
        message.warning(response.data.message);
      }
    } catch (error: any) {
      const errorMessage = error.response?.data?.message || 'Failed to test Microsoft Teams connection';
      setTeamsTestResult({
        success: false,
        message: errorMessage,
      });
      message.error(errorMessage);
    } finally {
      setTestingTeams(false);
    }
  };

  const handleRemoveTeams = async () => {
    if (!company) return;

    setRemovingTeams(true);
    try {
      const response = await api.delete(`/companies/${company.companyId}/teams`);

      const affectedCount = response.data?.affectedApproversCount || 0;
      if (affectedCount > 0) {
        message.warning(
          `Microsoft Teams configuration removed. ${affectedCount} approver(s) have Teams channels that will no longer receive notifications.`,
          5
        );
      } else {
        message.success('Microsoft Teams configuration removed successfully');
      }

      teamsForm.resetFields();
      await fetchTeamsConfig();
      setTeamsTestResult(null);
    } catch (error: any) {
      console.error('Failed to remove Teams config:', error);
      message.error(error.response?.data?.message || 'Failed to remove Microsoft Teams configuration');
    } finally {
      setRemovingTeams(false);
    }
  };

  // Check if account is pending closure
  const isPendingClosure = company?.status === 'pending_closure';

  // Cancel account closure
  const handleCancelClosure = async () => {
    setCancellingClosure(true);
    try {
      await api.post('/companies/me/cancel-closure');
      message.success('Account closure cancelled. Your account is now active.');
      await fetchCompanyData();
      // Notify layout banner to refresh
      notifyClosureStatusChanged();
    } catch (error: any) {
      console.error('Failed to cancel closure:', error);
      const errorMessage = error.response?.data?.message || 'Failed to cancel account closure';
      message.error(errorMessage);
    } finally {
      setCancellingClosure(false);
    }
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div>
        <Title level={2}>
          <TeamOutlined /> Company Settings
        </Title>
        <Text type="secondary">
          Manage your company profile and integrations
        </Text>
      </div>

      {loading ? (
        <Card>
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
          </div>
        </Card>
      ) : (
        <>
          {/* Company Information */}
          <Card title="Company Information">
            {!canEdit && (
              <Alert
                message="View Only"
                description="Only company admins can edit company settings."
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
              />
            )}
            <Form
              form={form}
              layout="vertical"
              onFinish={handleSave}
              disabled={saving || !canEdit}
            >
              <Form.Item
                label="Company Name"
                name="companyName"
                rules={canEdit ? [
                  { required: true, message: 'Please enter company name' },
                  { min: 2, message: 'Company name must be at least 2 characters' },
                  { max: 100, message: 'Company name must not exceed 100 characters' },
                ] : []}
              >
                <Input placeholder="Enter company name" size="large" disabled={!canEdit} />
              </Form.Item>

              <div style={{ marginBottom: 24 }}>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Company ID
                </Text>
                <div style={{ marginTop: 4 }}>
                  <Text
                    copyable={{ text: company?.companyId, icon: <CopyOutlined style={{ color: '#8c8c8c' }} /> }}
                    style={{ fontFamily: 'monospace', fontSize: '13px' }}
                  >
                    {company?.companyId}
                  </Text>
                </div>
              </div>

              <Divider />

              <Form.Item
                label={
                  <Space>
                    <GlobalOutlined />
                    <span>Default Timezone</span>
                  </Space>
                }
                name="timezone"
                extra="This timezone will be used as the default for all team members who haven't set their own preference."
              >
                <Select
                  size="large"
                  style={{ maxWidth: 400 }}
                  disabled={!canEdit}
                  showSearch
                  optionFilterProp="label"
                  options={getTimezoneOptions()}
                />
              </Form.Item>

              <Divider />

              <Title level={5}>
                <Space>
                  <MailOutlined />
                  <span>Marketing Preferences</span>
                </Space>
              </Title>

              <Form.Item
                name="marketingConsent"
                valuePropName="checked"
                label="Product updates and tips"
              >
                <Switch
                  disabled={!canEdit}
                  onChange={(checked) => {
                    // When toggled on, default to user's email if field is empty
                    if (checked && !form.getFieldValue('marketingEmail') && user?.email) {
                      form.setFieldsValue({ marketingEmail: user.email });
                    }
                  }}
                />
              </Form.Item>

              <Form.Item
                label="Marketing email"
                name="marketingEmail"
                extra={marketingConsent ? "This email will receive product news and tips." : "Enable marketing consent above to configure email."}
                rules={canEdit && marketingConsent ? [
                  { required: true, message: 'Please enter an email address' },
                  { type: 'email', message: 'Please enter a valid email address' },
                ] : []}
              >
                <Input
                  placeholder="marketing@company.com"
                  prefix={<MailOutlined />}
                  size="large"
                  disabled={!canEdit || !marketingConsent}
                  style={{ maxWidth: 400 }}
                />
              </Form.Item>

              {canEdit && (
                <Form.Item>
                  <Button type="primary" htmlType="submit" loading={saving} size="large">
                    Save Changes
                  </Button>
                </Form.Item>
              )}
            </Form>
          </Card>

          {/* Account Details */}
          <Card title="Account">
            <Descriptions column={1} bordered>
              <Descriptions.Item label="Account Status">
                <Tag color={company?.status === 'active' ? 'success' : 'error'}>
                  {company?.status?.toUpperCase()}
                </Tag>
              </Descriptions.Item>
            </Descriptions>
          </Card>

          {/* Slack Integration */}
          <Card
            title={
              <Space>
                <SlackOutlined style={{ color: '#4A154B' }} />
                <span>Slack Integration</span>
                {slackConfig?.configured && (
                  <Tag color="green">Configured</Tag>
                )}
              </Space>
            }
          >
            {!canEdit && (
              <Alert
                message="View Only"
                description="Only company admins can configure Slack integration."
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
              />
            )}

            <Alert
              message="Company-Level Slack Integration"
              description="Configure your Slack workspace here. Project notification settings can then use Slack approvers to send approval requests to your team."
              type="info"
              showIcon
              icon={<InfoCircleOutlined />}
              style={{ marginBottom: 24 }}
            />

            {/* Setup Instructions - shown at top when not configured */}
            {!slackConfig?.configured && (
              <Alert
                message="Connect Your Slack Workspace"
                description={
                  <div>
                    <p>Install the Lassare app in your Slack workspace. Your workspace will be connected automatically.</p>
                    <div style={{ marginTop: 12 }}>
                      <button
                        onClick={handleSlackInstall}
                        disabled={slackInstallLoading}
                        style={{
                          background: 'none',
                          border: 'none',
                          padding: 0,
                          cursor: slackInstallLoading ? 'wait' : 'pointer',
                          opacity: slackInstallLoading ? 0.6 : 1,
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
                style={{ marginBottom: 24 }}
              />
            )}

            <Form
              form={slackForm}
              layout="vertical"
              onFinish={handleSaveSlack}
              disabled={savingSlack || !canEdit}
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
                    // Auto-uppercase the input
                    const value = e.target.value.toUpperCase();
                    slackForm.setFieldsValue({ workspaceId: value });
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
                    <Button type="primary" htmlType="submit" loading={savingSlack} size="large">
                      Save Slack Configuration
                    </Button>
                    {slackConfig?.configured && (
                      <Popconfirm
                        title="Remove Slack Configuration"
                        description={
                          slackApproversCount > 0
                            ? `Are you sure? ${slackApproversCount} approver(s) have Slack channels and will no longer receive notifications.`
                            : "Are you sure you want to remove your Slack configuration?"
                        }
                        onConfirm={handleRemoveSlack}
                        okText="Remove"
                        cancelText="Cancel"
                        okButtonProps={{ danger: true }}
                      >
                        <Button
                          danger
                          icon={<DeleteOutlined />}
                          loading={removingSlack}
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
                onClick={handleTestSlack}
                loading={testingSlack}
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

              {slackTestResult && (
                <Alert
                  message={slackTestResult.success ? 'Connection Test Successful' : 'Connection Test Failed'}
                  description={slackTestResult.message}
                  type={slackTestResult.success ? 'success' : 'error'}
                  showIcon
                  icon={slackTestResult.success ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
                  style={{ marginTop: 16 }}
                />
              )}
            </Space>

            {slackConfig?.configured && (
              <Alert
                message="Slack Connected"
                description={
                  <div>
                    <p>Your Slack workspace is configured. Next steps:</p>
                    <ol style={{ marginTop: 8, paddingLeft: 20 }}>
                      <li>Go to <strong>Settings → Approvers</strong> to add team members with Slack channels</li>
                      <li>Create approval policies in your projects that include these approvers</li>
                      <li>Approvers will receive Slack notifications when approval requests are created</li>
                    </ol>
                  </div>
                }
                type="success"
                showIcon
                style={{ marginTop: 24 }}
              />
            )}
          </Card>

          {/* Microsoft Teams Integration */}
          <Card
            title={
              <Space>
                <TeamsIcon style={{ color: '#5558AF' }} />
                <span>Microsoft Teams Integration</span>
                {teamsConfig?.configured && (
                  <Tag color="green">Configured</Tag>
                )}
              </Space>
            }
          >
            {!canEdit && (
              <Alert
                message="View Only"
                description="Only company admins can configure Microsoft Teams integration."
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
              />
            )}

            <Alert
              message="Company-Level Microsoft Teams Integration"
              description="Configure your Microsoft Teams tenant here. Project notification settings can then use Teams approvers to send approval requests to your team via Teams channels or direct messages."
              type="info"
              showIcon
              icon={<InfoCircleOutlined />}
              style={{ marginBottom: 24 }}
            />

            {/* Setup Instructions - shown at top when not configured */}
            {!teamsConfig?.configured && (
              <Alert
                message="Setup Instructions"
                description={
                  <div>
                    <p><strong>Before entering your tenant ID:</strong></p>
                    <ol style={{ marginTop: 8, paddingLeft: 20 }}>
                      <li>Install the Lassare Teams app in your Microsoft 365 tenant (contact support for the install link)</li>
                      <li>Once installed, enter your Tenant ID below and save</li>
                      <li>The system will verify the app is installed before saving</li>
                    </ol>
                  </div>
                }
                type="info"
                showIcon
                style={{ marginBottom: 24 }}
              />
            )}

            <Form
              form={teamsForm}
              layout="vertical"
              onFinish={handleSaveTeams}
              disabled={savingTeams || !canEdit}
            >
              <Form.Item
                label="Azure AD Tenant ID"
                name="tenantId"
                help="Your Microsoft 365 tenant ID (GUID format). Find it in the Azure Portal under Azure Active Directory → Properties."
                rules={canEdit ? [
                  { required: true, message: 'Please enter your Azure AD tenant ID' },
                  {
                    pattern: /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
                    message: 'Invalid format - must be a valid GUID (e.g., 12345678-1234-1234-1234-123456789012)',
                  },
                ] : []}
              >
                <Input
                  placeholder="12345678-1234-1234-1234-123456789012"
                  prefix={<WindowsOutlined />}
                  size="large"
                  disabled={!canEdit}
                />
              </Form.Item>

              <Form.Item
                label="Tenant Name (Optional)"
                name="tenantName"
                help="A friendly name to identify this tenant (e.g., your organization name)."
              >
                <Input
                  placeholder="Acme Corporation"
                  size="large"
                  disabled={!canEdit}
                />
              </Form.Item>

              <Paragraph type="secondary" style={{ marginBottom: 16 }}>
                <strong>How to find your Tenant ID:</strong>
                <ul style={{ marginTop: 8 }}>
                  <li>Sign in to the <a href="https://portal.azure.com" target="_blank" rel="noopener noreferrer">Azure Portal</a></li>
                  <li>Navigate to Azure Active Directory → Properties</li>
                  <li>Copy the "Tenant ID" value (GUID format)</li>
                  <li>Or use PowerShell: <code>Get-AzureADTenantDetail | Select ObjectId</code></li>
                </ul>
              </Paragraph>

              {canEdit && (
                <Form.Item>
                  <Space>
                    <Button type="primary" htmlType="submit" loading={savingTeams} size="large">
                      Save Teams Configuration
                    </Button>
                    {teamsConfig?.configured && (
                      <Popconfirm
                        title="Remove Microsoft Teams Configuration"
                        description={
                          teamsApproversCount > 0
                            ? `Are you sure? ${teamsApproversCount} approver(s) have Teams channels and will no longer receive notifications.`
                            : "Are you sure you want to remove your Microsoft Teams configuration?"
                        }
                        onConfirm={handleRemoveTeams}
                        okText="Remove"
                        cancelText="Cancel"
                        okButtonProps={{ danger: true }}
                      >
                        <Button
                          danger
                          icon={<DeleteOutlined />}
                          loading={removingTeams}
                          size="large"
                        >
                          Remove Teams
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
                onClick={handleTestTeams}
                loading={testingTeams}
                disabled={!teamsConfig?.configured}
                size="large"
              >
                Test Teams Connection
              </Button>

              {!teamsConfig?.configured && (
                <Text type="secondary">
                  Save a tenant ID to enable connection testing
                </Text>
              )}

              {teamsTestResult && (
                <Alert
                  message={teamsTestResult.success ? 'Connection Test Successful' : 'Connection Test Failed'}
                  description={teamsTestResult.message}
                  type={teamsTestResult.success ? 'success' : 'error'}
                  showIcon
                  icon={teamsTestResult.success ? <CheckCircleOutlined /> : <CloseCircleOutlined />}
                  style={{ marginTop: 16 }}
                />
              )}
            </Space>

            {teamsConfig?.configured && (
              <Alert
                message="Microsoft Teams Connected"
                description={
                  <div>
                    <p>Your Microsoft Teams tenant is configured. Next steps:</p>
                    <ol style={{ marginTop: 8, paddingLeft: 20 }}>
                      <li>Go to <strong>Settings → Approvers</strong> to add team members with Teams channels</li>
                      <li>Create approval policies in your projects that include these approvers</li>
                      <li>Approvers will receive Teams notifications when approval requests are created</li>
                    </ol>
                  </div>
                }
                type="success"
                showIcon
                style={{ marginTop: 24 }}
              />
            )}
          </Card>

          {/* Danger Zone - Account Closure (owner only) */}
          {canCloseAccount && (
            <Card
              id="close-account"
              title={
                <Space>
                  <WarningOutlined style={{ color: '#ff4d4f' }} />
                  <span style={{ color: '#ff4d4f' }}>Danger Zone</span>
                </Space>
              }
              style={{ borderColor: '#ff4d4f', marginBottom: 48 }}
            >
              {isPendingClosure ? (
                // Account is pending closure - show cancel option
                <div>
                  <Alert
                    type="warning"
                    showIcon
                    icon={<ExclamationCircleOutlined />}
                    message="Account Closure Pending"
                    description={
                      <div>
                        <p>
                          Your account is scheduled for permanent deletion on{' '}
                          <strong>
                            {company?.closureEffectiveAt
                              ? new Date(company.closureEffectiveAt).toLocaleDateString('en-US', {
                                  year: 'numeric',
                                  month: 'long',
                                  day: 'numeric',
                                })
                              : 'unknown date'}
                          </strong>.
                        </p>
                        <p>
                          You have <strong>{company?.daysUntilDeletion} day{company?.daysUntilDeletion !== 1 ? 's' : ''}</strong> to cancel this request.
                          Your API access will continue to work normally during this period.
                        </p>
                      </div>
                    }
                    style={{ marginBottom: 16 }}
                  />
                  <Button
                    type="primary"
                    size="large"
                    loading={cancellingClosure}
                    icon={<CheckCircleOutlined />}
                    onClick={() => {
                      modal.confirm({
                        title: 'Cancel Account Closure',
                        icon: <ExclamationCircleOutlined />,
                        content: 'Are you sure you want to cancel the account closure? Your account will be restored to active status.',
                        okText: 'Yes, Keep My Account',
                        cancelText: 'No',
                        onOk: handleCancelClosure,
                      });
                    }}
                  >
                    Cancel Account Closure
                  </Button>
                </div>
              ) : (
                // Account is active - show close option
                <div>
                  <Typography.Paragraph type="secondary">
                    Once you close your account, all your data will be permanently deleted after a 30-day grace period.
                    This action cannot be undone.
                  </Typography.Paragraph>
                  <Link href="/settings/company/close">
                    <Button danger size="large" icon={<DeleteOutlined />}>
                      Close Account...
                    </Button>
                  </Link>
                </div>
              )}
            </Card>
          )}
        </>
      )}
    </Space>
  );
}
