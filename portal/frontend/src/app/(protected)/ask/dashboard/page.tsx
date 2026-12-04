/**
 * Ask Dashboard Page
 *
 * ASK_ONLY_MODE: simplified dashboard for the Ask product
 *
 * Shows:
 * - Welcome message
 * - Setup status (API key + Slack)
 * - CTA to configure agent if not complete
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import {
  Card,
  Button,
  Typography,
  Space,
  Row,
  Col,
  Alert,
  Spin,
} from 'antd';
import {
  CheckCircleOutlined,
  ExclamationCircleOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;

interface SetupStatus {
  hasPersonalApiKey: boolean;
  hasSlackConnected: boolean;
  setupComplete: boolean;
}

export default function AskDashboardPage(): React.JSX.Element {
  const router = useRouter();
  const { user, isAuthenticated, isLoading } = useAuth();
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [loading, setLoading] = useState(true);

  // Redirect to signin if not authenticated
  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [isLoading, isAuthenticated, router]);

  // Fetch setup status
  const fetchData = useCallback(async () => {
    if (!isAuthenticated) return;

    setLoading(true);
    try {
      const setupRes = await api.get<SetupStatus>('/developer-setup');
      setSetupStatus(setupRes.data);
    } catch (error) {
      console.error('Failed to fetch dashboard data:', error);
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  if (isLoading || loading) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!user) {
    return <div>Loading...</div>;
  }

  const isSetupComplete = setupStatus?.setupComplete ?? false;

  return (
    <div>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Header */}
        <div>
          <Space align="center" style={{ marginBottom: 8 }}>
            <Title level={2} style={{ margin: 0 }}>
              Welcome{user.fullName ? `, ${user.fullName.split(' ')[0]}` : ''}!
            </Title>
          </Space>
          <Paragraph type="secondary" style={{ fontSize: 16, margin: 0 }}>
            {isSetupComplete
              ? 'Your agent is configured.'
              : 'Get started by configuring your AI agent.'}
          </Paragraph>
        </div>

        {/* Setup Required Alert */}
        {!isSetupComplete && (
          <Alert
            type="info"
            showIcon
            icon={<ThunderboltOutlined />}
            message="Complete your setup"
            description={
              <Space direction="vertical" size="small">
                <Text>
                  {!setupStatus?.hasPersonalApiKey && !setupStatus?.hasSlackConnected
                    ? 'Create an API key and connect Slack to start using Lassare.'
                    : !setupStatus?.hasPersonalApiKey
                      ? 'Create an API key to authenticate your agent.'
                      : 'Connect Slack to receive questions from your agent.'}
                </Text>
                <Button
                  type="primary"
                  icon={<ThunderboltOutlined />}
                  onClick={() => router.push('/developer-setup')}
                >
                  Configure Agent
                </Button>
              </Space>
            }
          />
        )}

        {/* Setup Status Card */}
        <Card title="Setup Status">
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Row gutter={[16, 16]}>
              <Col xs={24} sm={12}>
                <Space>
                  {setupStatus?.hasPersonalApiKey ? (
                    <CheckCircleOutlined style={{ color: '#52c41a', fontSize: 20 }} />
                  ) : (
                    <ExclamationCircleOutlined style={{ color: '#faad14', fontSize: 20 }} />
                  )}
                  <div>
                    <Text strong>API Key</Text>
                    <br />
                    <Text type="secondary">
                      {setupStatus?.hasPersonalApiKey ? 'Created' : 'Not created'}
                    </Text>
                  </div>
                </Space>
              </Col>
              <Col xs={24} sm={12}>
                <Space>
                  {setupStatus?.hasSlackConnected ? (
                    <CheckCircleOutlined style={{ color: '#52c41a', fontSize: 20 }} />
                  ) : (
                    <ExclamationCircleOutlined style={{ color: '#faad14', fontSize: 20 }} />
                  )}
                  <div>
                    <Text strong>Slack</Text>
                    <br />
                    <Text type="secondary">
                      {setupStatus?.hasSlackConnected ? 'Connected' : 'Not connected'}
                    </Text>
                  </div>
                </Space>
              </Col>
            </Row>
            <Button
              onClick={() => router.push('/developer-setup')}
            >
              {isSetupComplete ? 'Manage Configuration' : 'View Setup'}
            </Button>
          </Space>
        </Card>
      </Space>
    </div>
  );
}
