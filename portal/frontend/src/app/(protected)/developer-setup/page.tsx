/**
 * MCP Setup Page
 *
 * Unified view for MCP configuration:
 * 1. Status bar showing connection state
 * 2. Agent configuration download
 * 3. Manage section for key/Slack operations
 *
 * Replaced OAuth with "Verify Slack" using bot token email lookup.
 *
 * Updated: Inline company Slack setup for admins when not configured.
 * - No company Slack + not admin → "Ask your admin" message
 * - No company Slack + admin → Show inline Slack setup
 * - Company Slack set + no personal → Show "Verify Slack" button
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useSearchParams } from 'next/navigation';
import {
  Typography,
  Card,
  Space,
  Button,
  Alert,
  Input,
  Tag,
  Spin,
  Popconfirm,
  Divider,
  Select,
  Row,
  Col,
  Collapse,
} from 'antd';
import { App } from 'antd';
import {
  KeyOutlined,
  SlackOutlined,
  CopyOutlined,
  CheckCircleOutlined,
  SyncOutlined,
  DeleteOutlined,
  CodeOutlined,
  QuestionCircleOutlined,
  GithubOutlined,
  DownloadOutlined,
  SettingOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons';
import { useAuth } from '@/contexts/AuthContext';
import { apiClient } from '@/services/api-client';
import SlackCompanySetup from '@/components/SlackCompanySetup';
import McpIcon from '@/components/icons/McpIcon';

const { Title, Text, Paragraph } = Typography;

interface SetupStatus {
  hasPersonalApiKey: boolean;
  apiKeyPrefix: string | null;
  hasCompanySlack: boolean;
  hasSlackConnected: boolean;
  slackUserId: string | null;
  slackDisplayName: string | null;
  mcpUrl: string;
  setupComplete: boolean;
  companyId: string;
  askMessageCleanup: string;
}

interface CreateKeyResponse {
  apiKeyId: string;
  apiKey: string;
  createdAt: string;
}

interface MCPConfigResponse {
  configSnippet: string;
  mcpUrl: string;
  instructions: string;
}

interface AgentInfo {
  id: string;
  name: string;
  icon: string;
}

export default function DeveloperSetupPage(): React.JSX.Element {
  const { user, isAdmin } = useAuth();
  const userIsAdmin = isAdmin();
  const { message } = App.useApp();
  const searchParams = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [createdKey, setCreatedKey] = useState<string | null>(null);
  const [keyCopied, setKeyCopied] = useState(false);
  const [configCopied, setConfigCopied] = useState(false);
  const [mcpConfig, setMcpConfig] = useState<MCPConfigResponse | null>(null);
  const [actionLoading, setActionLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slackError, setSlackError] = useState<string | null>(null);
  const [slackConnecting, setSlackConnecting] = useState(false);
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<string | null>(null);
  const [slackDisconnecting, setSlackDisconnecting] = useState(false);
  const [slackSuccess, setSlackSuccess] = useState(false);
  const [slackLookupFailed, setSlackLookupFailed] = useState(false);
  const [slackAltEmail, setSlackAltEmail] = useState('');
  const [slackTriedEmail, setSlackTriedEmail] = useState<string | null>(null);
  const [companySlackJustConfigured, setCompanySlackJustConfigured] = useState(false);
  const [cleanupSaving, setCleanupSaving] = useState(false);
  const [wasRegenerated, setWasRegenerated] = useState(false);
  const [wasReconnected, setWasReconnected] = useState(false);

  // Handle Slack OAuth callback redirect params
  useEffect(() => {
    const slackInstalled = searchParams.get('slack_installed');
    const workspaceId = searchParams.get('workspace_id');
    const slackError = searchParams.get('slack_error');

    if (slackError) {
      setError(`Slack installation failed: ${slackError}`);
      window.history.replaceState({}, '', '/developer-setup');
      return;
    }

    if (slackInstalled === 'true' && workspaceId) {
      // Auto-connect: call PUT /companies/{id}/slack with the workspace ID
      autoConnectSlack(workspaceId);
      window.history.replaceState({}, '', '/developer-setup');
    }

    // Clean up legacy params
    const hasLegacyParams = searchParams.get('slack_connected');
    if (hasLegacyParams) {
      window.history.replaceState({}, '', '/developer-setup');
    }
  }, [searchParams]);

  const autoConnectSlack = async (workspaceId: string) => {
    try {
      // First fetch status to get companyId
      const statusRes = await apiClient.get<SetupStatus>('/developer-setup');
      const companyId = statusRes.data.companyId;

      await apiClient.put(`/companies/${companyId}/slack`, {
        workspaceId: workspaceId,
      });
      message.success('Slack workspace connected successfully!');
      setCompanySlackJustConfigured(true);
    } catch (err: any) {
      console.error('Failed to auto-connect Slack:', err);
      const errorMsg = err?.response?.data?.message || err?.message || 'Failed to connect Slack workspace';
      message.warning(`Slack app installed, but auto-connect failed: ${errorMsg}. You can enter the workspace ID manually.`);
    }
    // Refresh status either way
    fetchStatus();
  };

  // Fetch current setup status and agents list
  useEffect(() => {
    fetchStatus();
    fetchAgents();
  }, []);

  const fetchStatus = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await apiClient.get<SetupStatus>('/developer-setup');
      setStatus(response.data);
      // Don't fetch config here - wait for agent selection
    } catch (err) {
      console.error('Failed to fetch setup status:', err);
      setError('Failed to load setup status. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  // Fetch agent-specific config when agent is selected
  const fetchAgentConfig = async (agentId: string) => {
    try {
      const configResponse = await apiClient.get<MCPConfigResponse>(`/developer-setup/config?agent=${agentId}`);
      setMcpConfig(configResponse.data);
    } catch (err) {
      console.error('Failed to fetch agent config:', err);
    }
  };

  const fetchAgents = async () => {
    try {
      const response = await apiClient.get<{ agents: AgentInfo[] }>('/developer-setup/agents');
      setAgents(response.data.agents);
    } catch (err) {
      console.error('Failed to fetch agents:', err);
    }
  };

  // GitHub repo URL for agent configs
  const AGENT_CONFIGS_REPO = 'https://github.com/lassare-hq/agent-configs';

  const getGitHubLink = (agentId: string) => {
    return `${AGENT_CONFIGS_REPO}/tree/main/${agentId}`;
  };

  const getDownloadLink = (agentId: string) => {
    return `https://download-directory.github.io/?url=${encodeURIComponent(getGitHubLink(agentId))}`;
  };

  const handleDisconnectSlack = async () => {
    setSlackDisconnecting(true);
    setError(null);
    try {
      await apiClient.delete('/integrations/slack/connect');
      await fetchStatus();
    } catch (err) {
      console.error('Failed to disconnect Slack:', err);
      setError('Failed to disconnect Slack. Please try again.');
    } finally {
      setSlackDisconnecting(false);
    }
  };

  const handleCreateApiKey = async () => {
    const isRegenerating = status?.hasPersonalApiKey === true;
    setActionLoading(true);
    setError(null);
    try {
      const response = await apiClient.post<CreateKeyResponse>('/developer-setup/api-key');
      setCreatedKey(response.data.apiKey);
      setKeyCopied(false);
      setWasRegenerated(isRegenerating);
      await fetchStatus();
    } catch (err: any) {
      console.error('Failed to create API key:', err);
      const message = err?.response?.data?.detail || err?.message || 'Failed to create API key';
      setError(message);
    } finally {
      setActionLoading(false);
    }
  };

  const handleRevokeApiKey = async () => {
    setActionLoading(true);
    setError(null);
    try {
      await apiClient.delete('/developer-setup/api-key');
      setCreatedKey(null);
      setKeyCopied(false);
      await fetchStatus();
    } catch (err: any) {
      console.error('Failed to revoke API key:', err);
      const message = err?.response?.data?.detail || err?.message || 'Failed to revoke API key';
      setError(message);
    } finally {
      setActionLoading(false);
    }
  };

  const copyToClipboard = (text: string, type: 'key' | 'config') => {
    navigator.clipboard.writeText(text);
    if (type === 'key') {
      setKeyCopied(true);
    } else {
      setConfigCopied(true);
    }
  };

  // Verify Slack using bot token email lookup (no OAuth redirect)
  const handleVerifySlack = async (altEmail?: string) => {
    const isReconnecting = status?.hasSlackConnected === true;
    setSlackConnecting(true);
    setSlackError(null);
    setSlackLookupFailed(false);
    try {
      const payload = altEmail ? { email: altEmail } : undefined;
      const response = await apiClient.post<{
        success: boolean;
        slackUserId: string;
        slackDisplayName: string;
        message: string;
        usedEmail: string;
      }>('/integrations/slack/connect', payload);

      if (response.data.success) {
        setSlackSuccess(true);
        setSlackAltEmail('');
        setSlackTriedEmail(null);
        setWasReconnected(isReconnecting);
        message.success(`Connected as @${response.data.slackDisplayName || response.data.slackUserId}`);
        await fetchStatus();
      }
    } catch (err: any) {
      // apiClient interceptor normalizes errors to: { error, message, details, status }
      // NOT err.response.data - the error IS the normalized object
      const errorCode = (err?.details?.error || err?.error || '').toLowerCase();
      const errorMessage = err?.message || 'Failed to verify Slack connection';
      const details = err?.details || {};

      console.log('Slack verify error:', { errorCode, errorMessage, details, rawErr: err });

      if (errorCode === 'user_not_found') {
        // Show alternate email input
        setSlackLookupFailed(true);
        setSlackTriedEmail(details.usedEmail || details.used_email || null);
      } else if (errorCode === 'slack_not_active' || errorCode === 'no_slack_workspace') {
        // Workspace was cleared by the backend — refresh to show "Add to Slack"
        setSlackError(errorMessage);
        fetchStatus();
      } else {
        setSlackError(errorMessage);
      }
    } finally {
      setSlackConnecting(false);
    }
  };

  // Callback when company Slack is configured inline
  const handleCompanySlackConfigured = () => {
    setCompanySlackJustConfigured(true);
    fetchStatus(); // Refresh status to get updated hasCompanySlack
  };

  // Handler for changing message cleanup preference
  const handleCleanupChange = async (value: string) => {
    setCleanupSaving(true);
    try {
      await apiClient.put('/developer-setup/preferences', {
        askMessageCleanup: value,
      });
      // Update local state optimistically
      setStatus(prev => prev ? { ...prev, askMessageCleanup: value } : prev);
      message.success('Message cleanup preference saved');
    } catch (err) {
      console.error('Failed to save cleanup preference:', err);
      message.error('Failed to save preference');
    } finally {
      setCleanupSaving(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '60px' }}>
        <Spin size="large" />
        <div style={{ marginTop: 16 }}>
          <Text type="secondary">Loading setup status...</Text>
        </div>
      </div>
    );
  }

  const isFullySetup = status?.hasPersonalApiKey && status?.hasSlackConnected;

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div>
        <Title level={2} style={{ marginBottom: 8 }}>
          <McpIcon size={28} style={{ marginRight: 12 }} />
          Agent Setup
        </Title>
        <Paragraph type="secondary" style={{ fontSize: 16, margin: 0 }}>
          Configure your AI coding agent to use Lassare MCP tools.
        </Paragraph>
      </div>

      {/* Status Bar */}
      <Card size="small">
        <Row gutter={[24, 12]} align="middle">
          <Col>
            <Space>
              {status?.hasPersonalApiKey ? (
                <Tag icon={<CheckCircleOutlined />} color="success">
                  API Key: {status.apiKeyPrefix || 'lsk_****'}...
                </Tag>
              ) : (
                <Tag>API Key Not Created</Tag>
              )}
            </Space>
          </Col>
          <Col>
            <Space>
              {status?.hasSlackConnected ? (
                <Tag icon={<SlackOutlined />} color="purple">
                  @{status.slackDisplayName || status.slackUserId}
                </Tag>
              ) : status?.hasCompanySlack ? (
                <Tag icon={<SlackOutlined />}>Slack Not Connected</Tag>
              ) : (
                <Tag>Slack App Not Installed</Tag>
              )}
            </Space>
          </Col>
        </Row>
      </Card>

      {/* MCP Endpoint URL */}
      {status?.mcpUrl && (
        <Card size="small">
          <Space direction="vertical" size="small" style={{ width: '100%' }}>
            <Row gutter={[16, 8]} align="middle">
              <Col flex="auto">
                <Space>
                  <Text strong>MCP Endpoint:</Text>
                  <Text code copyable style={{ fontSize: 13 }}>
                    {status.mcpUrl}/mcp
                  </Text>
                </Space>
              </Col>
            </Row>
            <Text type="secondary" style={{ fontSize: 12 }}>
              MCP provides the <strong>ask</strong> tool for questions via Slack DM.
              {/* Hide approval workflow text for Ask mode (Feature 007) */}
              {process.env.NEXT_PUBLIC_ASK_ONLY_MODE !== 'true' && (
                <> For approval workflows, use the Lassare SDK with <code>pause_for_human()</code>.</>
              )}
            </Text>
          </Space>
        </Card>
      )}

      {/* General errors (positioned after status cards, before action cards) */}
      {error && (
        <Alert
          type="error"
          message="Error"
          description={error}
          showIcon
          closable
          onClose={() => setError(null)}
        />
      )}

      {/* Setup Required: API Key */}
      {!status?.hasPersonalApiKey && (
        <Card
          title={<Space><KeyOutlined /><span>Create Your API Key</span></Space>}
        >
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Paragraph type="secondary">
              Create a personal API key to authenticate with the MCP server.
              This key is linked to your account and Slack for receiving responses.
            </Paragraph>
            <Button
              type="primary"
              icon={<KeyOutlined />}
              onClick={handleCreateApiKey}
              loading={actionLoading}
              size="large"
            >
              Create API Key
            </Button>
          </Space>
        </Card>
      )}

      {/* Just Created Key - Show it once as an alert banner */}
      {createdKey && (
        <Alert
          type="warning"
          message="Save your new API key now - it won't be shown again!"
          description={
            <Space direction="vertical" size="small" style={{ width: '100%', marginTop: 8 }}>
              <Input.Group compact style={{ display: 'flex' }}>
                <Input
                  value={createdKey}
                  readOnly
                  style={{ fontFamily: 'monospace', flex: 1 }}
                  size="large"
                />
                <Button
                  type="primary"
                  icon={keyCopied ? <CheckCircleOutlined /> : <CopyOutlined />}
                  onClick={() => copyToClipboard(createdKey, 'key')}
                  size="large"
                >
                  {keyCopied ? 'Copied!' : 'Copy'}
                </Button>
              </Input.Group>
              {keyCopied && (
                <Button type="link" onClick={() => setCreatedKey(null)} style={{ padding: 0 }}>
                  Dismiss - I've saved my key
                </Button>
              )}
            </Space>
          }
          showIcon
          icon={<KeyOutlined />}
        />
      )}

      {/* Restart reminder after key regeneration */}
      {createdKey && wasRegenerated && (
        <Alert
          type="info"
          showIcon
          icon={<InfoCircleOutlined />}
          message="Restart your coding agent"
          description="If you already have an MCP server configured, restart your coding agent to use the new API key."
          closable
        />
      )}

      {/* Setup Required: Slack Connection */}
      {status?.hasPersonalApiKey && !status?.hasSlackConnected && (
        <Card
          title={<Space><SlackOutlined /><span>Connect Slack</span></Space>}
        >
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            {/* Case 1: Company Slack NOT configured */}
            {!status?.hasCompanySlack && !companySlackJustConfigured && (
              <>
                {userIsAdmin ? (
                  // Admin: Show inline company Slack setup
                  <>
                    <Alert
                      type="info"
                      showIcon
                      icon={<InfoCircleOutlined />}
                      message="Slack workspace not configured"
                      description="Your company's Slack workspace isn't connected yet. As an admin, you can set it up here."
                    />
                    <SlackCompanySetup
                      companyId={status.companyId}
                      canEdit={true}
                      compact={true}
                      showRemove={true}
                      onConfigured={handleCompanySlackConfigured}
                    />
                    {process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true' ? (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        You can change the workspace later in the Manage section below.
                      </Text>
                    ) : (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        To change the workspace later, go to <a href="/settings/company">Settings → Company</a>.
                      </Text>
                    )}
                  </>
                ) : (
                  // Non-admin: Ask them to contact admin
                  <Alert
                    type="warning"
                    showIcon
                    message="Slack workspace not configured"
                    description={
                      <span>
                        Your company's Slack workspace hasn't been connected yet.
                        Please ask your company admin to configure Slack.
                      </span>
                    }
                  />
                )}
              </>
            )}

            {/* Case 2: Company Slack IS configured (or just configured) - verify personal connection */}
            {(status?.hasCompanySlack || companySlackJustConfigured) && (
              <>
                <Paragraph type="secondary">
                  We'll find your Slack account using your email address.
                  Once verified, the ask tool can send you DMs when your AI agent has questions.
                </Paragraph>

                {/* Show error inline if any */}
                {slackError && (
                  <Alert
                    type="error"
                    showIcon
                    message="Verification failed"
                    description={slackError}
                    closable
                    onClose={() => setSlackError(null)}
                  />
                )}

                {!slackLookupFailed ? (
                  <>
                    <Alert
                      type="info"
                      showIcon
                      message="How it works"
                      description="We'll look up your Slack account using your login email. Make sure you're in your company's Slack workspace."
                    />
                    <Button
                      type="primary"
                      icon={<SlackOutlined />}
                      size="large"
                      loading={slackConnecting}
                      onClick={() => handleVerifySlack()}
                    >
                      {slackConnecting ? 'Verifying...' : 'Verify Slack Connection'}
                    </Button>
                  </>
                ) : (
                  <>
                    <Alert
                      type="warning"
                      showIcon
                      message="Email not found in Slack"
                      description={
                        <Space direction="vertical" size={4}>
                          <span>
                            No Slack user found with <strong>{slackTriedEmail || 'your login email'}</strong>.
                          </span>
                          <span>
                            Your Slack email might be different. You can find it in Slack under Profile → Edit Profile.
                          </span>
                        </Space>
                      }
                    />
                    <Input
                      placeholder="Enter your Slack email address"
                      value={slackAltEmail}
                      onChange={(e) => setSlackAltEmail(e.target.value)}
                      size="large"
                      type="email"
                      autoFocus
                    />
                    <Space>
                      <Button
                        type="primary"
                        icon={<SlackOutlined />}
                        size="large"
                        loading={slackConnecting}
                        disabled={!slackAltEmail}
                        onClick={() => handleVerifySlack(slackAltEmail)}
                      >
                        {slackConnecting ? 'Verifying...' : 'Try Again'}
                      </Button>
                      <Button
                        size="large"
                        onClick={() => {
                          setSlackLookupFailed(false);
                          setSlackAltEmail('');
                          setSlackTriedEmail(null);
                        }}
                      >
                        Cancel
                      </Button>
                    </Space>
                  </>
                )}

                {/* Note about changing workspace */}
                {userIsAdmin && (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true'
                      ? 'You can change the workspace later in the Manage section below.'
                      : <>To change the Slack workspace, go to <a href="/settings/company">Settings → Company</a>.</>
                    }
                  </Text>
                )}
                {!userIsAdmin && (
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    To change the Slack workspace, ask your company admin.
                  </Text>
                )}
              </>
            )}
          </Space>
        </Card>
      )}

      {/* Slack just connected success message */}
      {slackSuccess && status?.hasSlackConnected && (
        <Alert
          type="success"
          showIcon
          message="Slack Connected!"
          description={`You're now connected as @${status.slackDisplayName || status.slackUserId}. The ask tool can now send you DMs.`}
          closable
          onClose={() => setSlackSuccess(false)}
        />
      )}

      {/* Restart reminder after Slack reconnection */}
      {slackSuccess && wasReconnected && (
        <Alert
          type="info"
          showIcon
          icon={<InfoCircleOutlined />}
          message="Restart your coding agent"
          description="If you already have an MCP server configured, restart your coding agent to pick up the new Slack connection."
          closable
        />
      )}

      {/* Main Content: Agent Configuration (show when setup complete or has API key) */}
      {status?.hasPersonalApiKey && (
        <Card
          title={<Space><CodeOutlined /><span>Agent Configuration</span></Space>}
        >
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            <Paragraph type="secondary">
              Select your AI coding agent to see the MCP configuration.
            </Paragraph>

            <div style={{ maxWidth: 320 }}>
              <div style={{
                border: '1px solid #d9d9d9',
                borderRadius: 8,
              }}>
                <Select
                  placeholder="Choose your agent..."
                  size="large"
                  variant="borderless"
                  style={{ width: '100%' }}
                  value={selectedAgent}
                  onChange={(value) => {
                    setSelectedAgent(value);
                    setConfigCopied(false);
                    if (value) {
                      fetchAgentConfig(value);
                    } else {
                      setMcpConfig(null);
                    }
                  }}
                  options={agents.map(agent => ({
                    value: agent.id,
                    label: agent.name,
                  }))}
                />
              </div>
            </div>

            {selectedAgent && mcpConfig && (
              <>
                <Divider style={{ margin: '16px 0' }} />

                <div>
                  <Text strong style={{ display: 'block', marginBottom: 8 }}>
                    MCP Configuration
                  </Text>
                  <div
                    style={{
                      backgroundColor: '#1e1e1e',
                      borderRadius: 8,
                      padding: 16,
                      position: 'relative',
                    }}
                  >
                    <pre
                      style={{
                        margin: 0,
                        color: '#d4d4d4',
                        fontFamily: 'Monaco, Menlo, monospace',
                        fontSize: 13,
                        lineHeight: 1.5,
                        overflow: 'auto',
                      }}
                    >
                      {mcpConfig.configSnippet}
                    </pre>
                    <Button
                      type="primary"
                      ghost
                      icon={configCopied ? <CheckCircleOutlined /> : <CopyOutlined />}
                      onClick={() => copyToClipboard(mcpConfig.configSnippet, 'config')}
                      style={{ position: 'absolute', top: 8, right: 8 }}
                      size="small"
                    >
                      {configCopied ? 'Copied!' : 'Copy'}
                    </Button>
                  </div>
                  <Text type="secondary" style={{ display: 'block', marginTop: 8, fontSize: 12 }}>
                    Replace <code>YOUR_API_KEY</code> with your API key shown above.
                  </Text>
                </div>

                <div>
                  <Text strong style={{ display: 'block', marginBottom: 8 }}>
                    Full Setup Instructions
                  </Text>
                  <Paragraph type="secondary" style={{ marginBottom: 12 }}>
                    For install scripts, slash commands, hooks, and detailed setup instructions:
                  </Paragraph>
                  <Space size="middle">
                    <Button
                      type="primary"
                      icon={<DownloadOutlined />}
                      size="large"
                      onClick={() => window.open(getDownloadLink(selectedAgent), '_blank')}
                    >
                      Download
                    </Button>
                    <Button
                      icon={<GithubOutlined />}
                      size="large"
                      onClick={() => window.open(getGitHubLink(selectedAgent), '_blank')}
                    >
                      View on GitHub
                    </Button>
                  </Space>
                </div>
              </>
            )}
          </Space>
        </Card>
      )}

      {/* Manage Section */}
      {status?.hasPersonalApiKey && (
        <Card
          title={<Space><SettingOutlined /><span>Manage</span></Space>}
        >
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            {/* API Key Actions */}
            <div>
              <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                <Paragraph type="secondary" style={{ margin: 0 }}>
                  Regenerate your API key if compromised, or delete it to revoke access.
                </Paragraph>
                <Space wrap size="middle">
                  <Popconfirm
                    title="Regenerate API Key?"
                    description="Your previous key will be revoked immediately and stop working."
                    onConfirm={handleCreateApiKey}
                    okText="Regenerate"
                    cancelText="Cancel"
                    okButtonProps={{ danger: true }}
                  >
                    <Button icon={<SyncOutlined />} loading={actionLoading} size="large">
                      Regenerate API Key
                    </Button>
                  </Popconfirm>
                  <Popconfirm
                    title="Delete API Key?"
                    description="Your MCP integration will stop working."
                    onConfirm={handleRevokeApiKey}
                    okText="Delete"
                    cancelText="Cancel"
                    okButtonProps={{ danger: true }}
                  >
                    <Button danger icon={<DeleteOutlined />} loading={actionLoading} size="large">
                      Delete API Key
                    </Button>
                  </Popconfirm>
                </Space>
              </Space>
            </div>

            {/* Slack Actions */}
            {status?.hasSlackConnected && (
              <div>
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <Paragraph type="secondary" style={{ margin: 0 }}>
                    Disconnect your Slack to use a different account.
                  </Paragraph>
                  <Popconfirm
                    title="Disconnect Slack?"
                    description="You can reconnect with a different email afterwards."
                    onConfirm={handleDisconnectSlack}
                    okText="Disconnect"
                    cancelText="Cancel"
                  >
                    <Button
                      icon={<SlackOutlined />}
                      loading={slackDisconnecting}
                      size="large"
                    >
                      Disconnect @{status.slackDisplayName || status.slackUserId}
                    </Button>
                  </Popconfirm>
                </Space>
              </div>
            )}

            {/* Message Cleanup Setting */}
            {status?.hasSlackConnected && (
              <>
                <Divider style={{ margin: '8px 0' }} />
                <div>
                  <Text strong>Message Cleanup</Text>
                  <Paragraph type="secondary" style={{ margin: '8px 0' }}>
                    When to delete answered questions from your Slack DM.
                  </Paragraph>
                  <Select
                    value={status?.askMessageCleanup || 'daily'}
                    onChange={handleCleanupChange}
                    loading={cleanupSaving}
                    disabled={cleanupSaving}
                    options={[
                      { value: 'daily', label: 'After 24 hours' },
                      { value: 'hourly', label: 'After 1 hour' },
                      { value: 'immediate', label: 'Immediately after answer' },
                      { value: 'never', label: 'Never' },
                    ]}
                    style={{ width: 240 }}
                  />
                </div>
              </>
            )}

            {/* Slack Workspace (admin only — in ask-only mode there's no Settings → Company) */}
            {userIsAdmin && status?.hasCompanySlack && (
              <>
                <Divider style={{ margin: '8px 0' }} />
                <div>
                  <Text strong>Slack Workspace</Text>
                  <Paragraph type="secondary" style={{ margin: '8px 0' }}>
                    Change or remove your company's connected Slack workspace.
                  </Paragraph>
                  <SlackCompanySetup
                    companyId={status.companyId}
                    canEdit={true}
                    compact={false}
                    showRemove={true}
                    onConfigured={() => fetchStatus()}
                    onRemoved={() => {
                      setCompanySlackJustConfigured(false);
                      fetchStatus();
                    }}
                  />
                </div>
              </>
            )}

            {/* Documentation Link */}
            <Divider style={{ margin: '8px 0' }} />
            <Button
              type="link"
              icon={<QuestionCircleOutlined />}
              onClick={() => window.open('https://github.com/lassare-hq/agent-configs', '_blank')}
              style={{ padding: 0 }}
            >
              View Documentation
            </Button>
          </Space>
        </Card>
      )}
    </Space>
  );
}
