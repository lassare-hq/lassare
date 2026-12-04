/**
 * Coder Dashboard
 *
 * Simplified dashboard for coder role users.
 * Shows usage stats and quick access to Agent Setup.
 *
 * Features:
 * - Welcome message
 * - Questions asked today/this period
 * - API key status
 * - Agent Setup CTA
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import {
  Card,
  Button,
  Typography,
  Space,
  Row,
  Col,
  Statistic,
  Alert,
  Skeleton,
} from 'antd';
import {
  ThunderboltOutlined,
  CheckCircleOutlined,
  QuestionCircleOutlined,
  KeyOutlined,
  RocketOutlined,
  MessageOutlined,
  ArrowRightOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;

interface SetupStatus {
  hasPersonalApiKey: boolean;
  apiKeyPrefix: string | null;
  hasSlackConnected: boolean;
  slackDisplayName: string | null;
  setupComplete: boolean;
}

interface UsageResponse {
  currentPeriod: {
    mcpAskCount: number;
    mcpQuestionsAnswered: number;
    period: string;
  };
}

export default function CoderDashboard(): React.JSX.Element {
  const router = useRouter();
  const { user } = useAuth();
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [usageStats, setUsageStats] = useState<UsageResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Fetch setup status and usage stats
  useEffect(() => {
    const fetchData = async () => {
      setLoading(true);
      try {
        const [setupRes, usageRes] = await Promise.all([
          api.get<SetupStatus>('/developer-setup'),
          api.get<UsageResponse>('/usage', { params: { periodType: 'monthly' } }),
        ]);

        setSetupStatus(setupRes.data);
        setUsageStats(usageRes.data);
      } catch (error) {
        console.error('Failed to fetch coder dashboard data:', error);
      } finally {
        setLoading(false);
      }
    };

    fetchData();
  }, []);

  const isSetupComplete = setupStatus?.setupComplete ?? false;
  const hasApiKey = setupStatus?.hasPersonalApiKey ?? false;
  const hasSlack = setupStatus?.hasSlackConnected ?? false;

  return (
    <div style={{ padding: '24px' }}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Welcome Header */}
        <div>
          <Title level={2} style={{ margin: 0 }}>
            Welcome, {user?.fullName || user?.email}!
          </Title>
          <Paragraph type="secondary">
            Your AI coding assistant dashboard. Ask questions and get answers via Slack.
          </Paragraph>
        </div>

        {/* Setup Status Alert */}
        {!loading && !isSetupComplete && (
          <Alert
            message="Complete Your Setup"
            description={
              <Space direction="vertical" size="small">
                <Text>
                  {!hasApiKey && !hasSlack
                    ? "You haven't created an API key or connected Slack yet."
                    : !hasApiKey
                    ? 'Create an API key to start using the ask tool.'
                    : 'Connect Slack to receive answers to your questions.'}
                </Text>
                <Button
                  type="primary"
                  size="small"
                  icon={<ThunderboltOutlined />}
                  onClick={() => router.push('/developer-setup')}
                >
                  Go to Agent Setup
                </Button>
              </Space>
            }
            type="warning"
            showIcon
            icon={<RocketOutlined />}
          />
        )}

        {/* Setup Complete Success */}
        {!loading && isSetupComplete && (
          <Alert
            message="Setup Complete"
            description={
              <Text>
                You're all set! Your API key ({setupStatus?.apiKeyPrefix}...) is active
                {setupStatus?.slackDisplayName && ` and connected to ${setupStatus.slackDisplayName}`}.
              </Text>
            }
            type="success"
            showIcon
            icon={<CheckCircleOutlined />}
          />
        )}

        {/* Quick Stats */}
        <Row gutter={[16, 16]}>
          <Col xs={24} sm={12} md={8}>
            <Card loading={loading}>
              <Statistic
                title="Questions Asked Today"
                value={usageStats?.currentPeriod?.mcpAskCount ?? 0}
                prefix={<QuestionCircleOutlined />}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} md={8}>
            <Card loading={loading}>
              <Statistic
                title="Questions Answered"
                value={usageStats?.currentPeriod?.mcpQuestionsAnswered ?? 0}
                prefix={<MessageOutlined />}
                valueStyle={{ color: '#52c41a' }}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} md={8}>
            <Card loading={loading}>
              <Statistic
                title="API Key"
                value={hasApiKey ? 'Active' : 'Not Created'}
                prefix={<KeyOutlined />}
                valueStyle={{ color: hasApiKey ? '#52c41a' : '#faad14' }}
              />
            </Card>
          </Col>
        </Row>

        {/* Monthly Usage */}
        {usageStats && (
          <Card title="This Month">
            <Row gutter={16}>
              <Col xs={12}>
                <Statistic title="Questions Asked" value={usageStats.currentPeriod.mcpAskCount} />
              </Col>
              <Col xs={12}>
                <Statistic title="Questions Answered" value={usageStats.currentPeriod.mcpQuestionsAnswered} />
              </Col>
            </Row>
          </Card>
        )}

        {/* Quick Actions */}
        <Card title="Quick Actions">
          <Space wrap size="middle">
            <Button
              type={isSetupComplete ? 'default' : 'primary'}
              icon={<ThunderboltOutlined />}
              size="large"
              onClick={() => router.push('/developer-setup')}
            >
              {isSetupComplete ? 'Agent Setup' : 'Complete Setup'}
              {!isSetupComplete && <ArrowRightOutlined style={{ marginLeft: 8 }} />}
            </Button>
          </Space>
        </Card>

        {/* How It Works - for new users */}
        {!loading && !isSetupComplete && (
          <Card title="How the Ask Tool Works">
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <Row gutter={[24, 16]}>
                <Col xs={24} sm={8}>
                  <Space direction="vertical" size={4} align="center" style={{ width: '100%', textAlign: 'center' }}>
                    <KeyOutlined style={{ fontSize: 32, color: '#1890ff' }} />
                    <Text strong>1. Get Your API Key</Text>
                    <Text type="secondary" style={{ fontSize: 13 }}>Create a personal API key in Agent Setup</Text>
                  </Space>
                </Col>
                <Col xs={24} sm={8}>
                  <Space direction="vertical" size={4} align="center" style={{ width: '100%', textAlign: 'center' }}>
                    <ThunderboltOutlined style={{ fontSize: 32, color: '#722ed1' }} />
                    <Text strong>2. Configure Your Agent</Text>
                    <Text type="secondary" style={{ fontSize: 13 }}>Add the MCP config to Claude Code, Cursor, etc.</Text>
                  </Space>
                </Col>
                <Col xs={24} sm={8}>
                  <Space direction="vertical" size={4} align="center" style={{ width: '100%', textAlign: 'center' }}>
                    <MessageOutlined style={{ fontSize: 32, color: '#52c41a' }} />
                    <Text strong>3. Ask Questions</Text>
                    <Text type="secondary" style={{ fontSize: 13 }}>Use the ask tool, get answers via Slack</Text>
                  </Space>
                </Col>
              </Row>
              <div style={{ textAlign: 'center', marginTop: 16 }}>
                <Button
                  type="primary"
                  icon={<RocketOutlined />}
                  size="large"
                  onClick={() => router.push('/developer-setup')}
                >
                  Get Started
                </Button>
              </div>
            </Space>
          </Card>
        )}
      </Space>
    </div>
  );
}
