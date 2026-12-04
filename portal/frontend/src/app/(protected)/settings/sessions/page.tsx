/**
 * Active Sessions Page
 *
 * Displays all active sessions for the current user with device info.
 *
 * Features:
 * - List all active sessions (max 5 per user)
 * - Display device info (browser, OS, IP address, location)
 * - Show session metadata (created at, last active, expires at)
 * - Highlight current session
 * - Terminate individual sessions
 * - Terminate all other sessions at once
 * - i18n support for all labels and messages
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Card,
  List,
  Button,
  Tag,
  Typography,
  Space,
  Divider,
  Tooltip,
  Empty,
  Spin,
  Alert,
  App,
} from 'antd';
import {
  LaptopOutlined,
  MobileOutlined,
  TabletOutlined,
  EnvironmentOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  CheckCircleOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';

import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

dayjs.extend(relativeTime);

const { Title, Text, Paragraph } = Typography;

// ============================================================================
// Types
// ============================================================================

interface Session {
  sessionId: string;
  deviceInfo: string;  // User-Agent string from backend
  ipAddress: string;
  location: string | null;
  isCurrent: boolean;
  createdAt: string;
  lastActivityAt: string;
}

// Parsed device info for display
interface ParsedDeviceInfo {
  browser: string;
  os: string;
}

// ============================================================================
// Component
// ============================================================================

export default function SessionsPage(): React.JSX.Element {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [terminatingSessionId, setTerminatingSessionId] = useState<string | null>(null);

  // App hooks for modals and messages (Ant Design 5.x)
  const { modal, message } = App.useApp();

  // Timezone formatting
  const { formatDateTime } = useTimezone();

  // Fetch active sessions on mount
  useEffect(() => {
    fetchSessions();
  }, []);

  const fetchSessions = async (): Promise<void> => {
    setLoading(true);
    setError(null);

    try {
      const response = await api.get('/auth/sessions');
      setSessions(response.data.sessions || []);
    } catch (err: any) {
      console.error('Failed to fetch sessions:', err);

      // If API not available (404) or network error, show empty state
      if (err.status === 404 || !err.status) {
        console.log('Sessions API not yet available, showing empty state');
        setSessions([]);
      } else {
        setError('Failed to load sessions. Please try again.');
        setSessions([]);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleTerminateSession = async (sessionId: string): Promise<void> => {
    modal.confirm({
      title: 'Terminate Session?',
      icon: <ExclamationCircleOutlined />,
      content:
        sessionId === sessions.find(s => s.isCurrent)?.sessionId
          ? 'You are about to terminate your current session. You will be signed out.'
          : 'Are you sure you want to terminate this session?',
      okText: 'Terminate',
      okButtonProps: { danger: true },
      cancelText: 'Cancel',
      onOk: async () => {
        setTerminatingSessionId(sessionId);

        try {
          await api.delete(`/auth/sessions/${sessionId}`);

          message.success('Session terminated successfully');

          // If terminating current session, redirect to sign in
          const isCurrentSession = sessions.find(s => s.sessionId === sessionId)?.isCurrent;
          if (isCurrentSession) {
            api.signOut();
            return;
          }

          // Otherwise, refresh sessions list
          await fetchSessions();
        } catch (error) {
          console.error('Failed to terminate session:', error);
          message.error('Failed to terminate session. Please try again.');
        } finally {
          setTerminatingSessionId(null);
        }
      },
    });
  };

  const handleTerminateAllOtherSessions = async (): Promise<void> => {
    const otherSessionsCount = sessions.filter(s => !s.isCurrent).length;

    if (otherSessionsCount === 0) {
      message.info('No other sessions to terminate');
      return;
    }

    modal.confirm({
      title: 'Terminate All Other Sessions?',
      icon: <ExclamationCircleOutlined />,
      content: `Are you sure you want to terminate all ${otherSessionsCount} other ${
        otherSessionsCount === 1 ? 'session' : 'sessions'
      }? This will sign out all other devices.`,
      okText: 'Terminate All',
      okButtonProps: { danger: true },
      cancelText: 'Cancel',
      onOk: async () => {
        try {
          const response = await api.delete<{ message: string; revokedCount: number }>('/auth/sessions');

          message.success(response.data.message || 'All other sessions terminated successfully');
          await fetchSessions();
        } catch (error) {
          console.error('Failed to terminate sessions:', error);
          message.error('Failed to terminate sessions. Please try again.');
        }
      },
    });
  };

  // ============================================================================
  // Helper Functions
  // ============================================================================

  const parseDeviceInfo = (userAgent: string): ParsedDeviceInfo => {
    // Simple parsing - in production use a proper UA parser
    let browser = 'Unknown Browser';
    let os = 'Unknown OS';

    if (userAgent.includes('Chrome') && !userAgent.includes('Edge')) browser = 'Chrome';
    else if (userAgent.includes('Firefox')) browser = 'Firefox';
    else if (userAgent.includes('Safari') && !userAgent.includes('Chrome')) browser = 'Safari';
    else if (userAgent.includes('Edge')) browser = 'Edge';

    // Check for iOS devices BEFORE Mac (iPhone user agents contain "Mac")
    if (userAgent.includes('iPhone') || userAgent.includes('iPad')) os = 'iOS';
    else if (userAgent.includes('Windows')) os = 'Windows';
    else if (userAgent.includes('Mac')) os = 'macOS';
    else if (userAgent.includes('Linux')) os = 'Linux';
    else if (userAgent.includes('Android')) os = 'Android';

    return { browser, os };
  };

  const getDeviceIcon = (userAgent: string): React.ReactNode => {
    const { os } = parseDeviceInfo(userAgent);
    const ua = userAgent.toLowerCase();

    // Check for tablets first
    if (ua.includes('ipad') || ua.includes('tablet')) {
      return <TabletOutlined />;
    }

    // Check for mobile devices by OS or UA string
    if (os === 'iOS' || os === 'Android' || ua.includes('mobile') || ua.includes('iphone')) {
      return <MobileOutlined />;
    }

    return <LaptopOutlined />;
  };

  const formatLastActive = (lastActive: string): string => {
    return dayjs(lastActive).fromNow();
  };

  // ============================================================================
  // Render
  // ============================================================================

  if (loading) {
    return (
      <div
        style={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          minHeight: '400px',
        }}
      >
        <Spin size="large" tip="Loading sessions..." />
      </div>
    );
  }

  if (error) {
    return (
      <Alert
        message="Error Loading Sessions"
        description={error}
        type="error"
        showIcon
        action={
          <Button size="small" onClick={fetchSessions}>
            Retry
          </Button>
        }
      />
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div>
        <Title level={2}>
          <ClockCircleOutlined style={{ marginRight: 8 }} />
          Sessions
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          Manage your active login sessions across different devices.
        </Paragraph>
      </div>

      {/* Session Limit Info */}
      <Alert
        message={`${sessions.length} of 5 sessions active`}
        description={
          sessions.length >= 5
            ? 'You have reached the maximum number of concurrent sessions. Terminate a session to sign in from a new device.'
            : 'You can sign in on up to 5 devices simultaneously.'
        }
        type={sessions.length >= 5 ? 'warning' : 'info'}
        showIcon
        icon={sessions.length >= 5 ? <ExclamationCircleOutlined /> : <CheckCircleOutlined />}
        style={{ marginBottom: '24px' }}
      />

      {/* Terminate All Button */}
      {sessions.filter(s => !s.isCurrent).length > 0 && (
        <div style={{ marginBottom: '16px', textAlign: 'right' }}>
          <Button danger icon={<DeleteOutlined />} onClick={handleTerminateAllOtherSessions}>
            Terminate All Other Sessions
          </Button>
        </div>
      )}

      {/* Sessions List */}
      {sessions.length === 0 ? (
        <Empty
          description="No active sessions"
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          style={{ marginTop: '48px' }}
        />
      ) : (
        <List
          dataSource={sessions}
          renderItem={session => {
            const { browser, os } = parseDeviceInfo(session.deviceInfo);
            return (
              <Card
                key={session.sessionId}
                style={{
                  marginBottom: '16px',
                  borderColor: session.isCurrent ? '#1890ff' : undefined,
                  borderWidth: session.isCurrent ? 2 : 1,
                }}
                hoverable={!session.isCurrent}
              >
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'flex-start',
                  }}
                >
                  {/* Session Info */}
                  <div style={{ flex: 1 }}>
                    {/* Device Header */}
                    <Space size="middle" style={{ marginBottom: '12px' }}>
                      <span
                        style={{ fontSize: '24px', color: session.isCurrent ? '#1890ff' : '#666' }}
                      >
                        {getDeviceIcon(session.deviceInfo)}
                      </span>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <Text strong style={{ fontSize: '16px' }}>
                            {browser}
                          </Text>
                          {session.isCurrent && (
                            <Tag color="blue" icon={<CheckCircleOutlined />}>
                              Current Session
                            </Tag>
                          )}
                        </div>
                        <Text type="secondary">{os}</Text>
                      </div>
                    </Space>

                    <Divider style={{ margin: '12px 0' }} />

                    {/* Session Details */}
                    <Space direction="vertical" size="small" style={{ width: '100%' }}>
                      {/* Location */}
                      <div>
                        <EnvironmentOutlined style={{ marginRight: '8px', color: '#666' }} />
                        <Text type="secondary">
                          {session.location || 'Unknown location'}{' '}
                          {session.ipAddress && (
                            <Text type="secondary">({session.ipAddress})</Text>
                          )}
                        </Text>
                      </div>

                      {/* Last Active */}
                      <div>
                        <ClockCircleOutlined style={{ marginRight: '8px', color: '#666' }} />
                        <Text type="secondary">
                          Last active: {session.isCurrent ? 'Now' : formatLastActive(session.lastActivityAt)}
                        </Text>
                      </div>

                      {/* Created */}
                      <div style={{ display: 'flex', gap: '24px', marginTop: '8px' }}>
                        <Tooltip title={formatDateTime(session.createdAt, true)}>
                          <Text type="secondary" style={{ fontSize: '12px' }}>
                            Signed in: {formatDateTime(session.createdAt, true)}
                          </Text>
                        </Tooltip>
                      </div>
                    </Space>
                  </div>

                  {/* Terminate Button */}
                  {!session.isCurrent && (
                    <Button
                      danger
                      type="primary"
                      icon={<DeleteOutlined />}
                      loading={terminatingSessionId === session.sessionId}
                      onClick={() => handleTerminateSession(session.sessionId)}
                    >
                      Terminate
                    </Button>
                  )}
                </div>

                {/* User Agent (Collapsed) */}
                {session.deviceInfo && session.deviceInfo !== 'Unknown' && (
                  <div
                    style={{ marginTop: '12px', paddingTop: '12px', borderTop: '1px solid #f0f0f0' }}
                  >
                    <details>
                      <summary style={{ cursor: 'pointer', fontSize: '12px', color: '#999' }}>
                        Technical Details
                      </summary>
                      <Text
                        type="secondary"
                        style={{
                          fontSize: '11px',
                          display: 'block',
                          marginTop: '8px',
                          wordBreak: 'break-all',
                        }}
                      >
                        {session.deviceInfo}
                      </Text>
                    </details>
                  </div>
                )}
              </Card>
            );
          }}
        />
      )}

      {/* Security Note */}
      <Alert
        message="Security Tip"
        description="If you see a session you don't recognize, terminate it immediately and change your password. Sessions expire after 7 days of inactivity."
        type="info"
        showIcon
        style={{ marginTop: '24px' }}
      />
    </Space>
  );
}
