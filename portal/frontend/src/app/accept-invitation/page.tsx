/**
 * Accept Invitation Page
 *
 * Invitation acceptance flow.
 *
 * User journey:
 * 1. User receives email with invitation link containing token
 * 2. Clicks link → lands on this page
 * 3. Sees invitation details (company, role, invited by)
 * 4. Can accept (redirects to signup) or decline
 * 5. If expired/invalid, shows error with support contact
 *
 * URL format: /accept-invitation?token=abc123xyz789
 */

'use client';

import React, { useEffect, useState, Suspense } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import { Card, Button, Result, Spin, Typography, Space, Descriptions, Alert, Tag, Form, Input, App } from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  WarningOutlined,
  MailOutlined,
  LockOutlined,
} from '@ant-design/icons';
import { EnvironmentAccessBadges } from '@/components/team/EnvironmentAccessBadges';
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Title, Text, Paragraph } = Typography;

interface InvitationDetails {
  invitationId: string;
  companyId: string;
  companyName: string;
  email: string;
  role: 'admin' | 'developer';
  environmentAccess: string[];
  invitedBy: string;
  inviterEmail: string;
  expiresAt: string;
}

function AcceptInvitationContent() {
  const { message } = App.useApp();
  const { formatDateTime } = useTimezone();
  const searchParams = useSearchParams();
  const router = useRouter();
  const token = searchParams?.get('token');

  const [loading, setLoading] = useState(true);
  const [invitation, setInvitation] = useState<InvitationDetails | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [accepting, setAccepting] = useState(false);

  // Validate invitation token on mount
  useEffect(() => {
    if (!token) {
      setError('Missing invitation token. Please check your invitation email.');
      setLoading(false);
      return;
    }

    validateInvitation(token);
  }, [token]);

  const validateInvitation = async (token: string) => {
    try {
      setLoading(true);
      setError(null);

      // Call backend API to validate token (public endpoint, no auth required)
      const response = await api.get<InvitationDetails>('/team/invitations/validate', {
        params: { token },
      });

      setInvitation(response.data);
    } catch (err: any) {
      console.error('Failed to validate invitation:', err);
      setError(err.message || 'Failed to validate invitation. The link may be expired or invalid.');
    } finally {
      setLoading(false);
    }
  };

  const handleAccept = async (values: { password: string; confirmPassword: string }) => {
    if (!invitation || !token) return;

    try {
      setAccepting(true);
      setError(null);

      // Call POST /team/invitations/accept endpoint (creates user + auto-logins)
      const response = await api.post<{
        message: string;
        accessToken: string;
        refreshToken: string;
        expiresIn: number;
        tokenType: string;
        user: {
          userId: string;
          email: string;
          role: string;
          companyId: string;
          environmentAccess: string[];
        };
      }>('/team/invitations/accept', {
        token,
        password: values.password,
      });

      // Check if backend returned tokens (auto-login) or redirect URL (manual signin)
      if (response.data.accessToken && response.data.refreshToken) {
        // Auto-login: Store JWT tokens in localStorage
        localStorage.setItem('accessToken', response.data.accessToken);
        localStorage.setItem('refreshToken', response.data.refreshToken);
        localStorage.setItem('user', JSON.stringify(response.data.user));
        message.success('Welcome to the team! Redirecting to dashboard...');
        router.push('/dashboard');
      } else {
        // Manual signin required: redirect to signin page with success message
        message.success('Account created successfully! Please sign in with your email and new password.');
        // Small delay to let user see the message
        setTimeout(() => {
          router.push(response.data.redirectTo || '/auth/signin');
        }, 1500);
      }
    } catch (err: any) {
      console.error('Failed to accept invitation:', err);
      setError(
        err.response?.data?.message ||
          err.message ||
          'Failed to accept invitation. Please try again.'
      );
    } finally {
      setAccepting(false);
    }
  };

  const handleDecline = () => {
    // Show confirmation, then redirect to home
    if (window.confirm('Are you sure you want to decline this invitation?')) {
      router.push('/');
    }
  };

  // Loading state
  if (loading) {
    return (
      <div
        style={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          minHeight: '100vh',
        }}
      >
        <Space direction="vertical" align="center">
          <Spin size="large" />
          <Text>Validating invitation...</Text>
        </Space>
      </div>
    );
  }

  // Error state
  if (error || !invitation) {
    return (
      <div
        style={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          minHeight: '100vh',
          padding: '24px',
        }}
      >
        <Card style={{ maxWidth: 600, width: '100%' }}>
          <Result
            status="error"
            icon={<WarningOutlined />}
            title="Invalid Invitation"
            subTitle={error || 'This invitation link is invalid or has expired.'}
            extra={[
              <Button key="home" type="primary" onClick={() => router.push('/')}>
                Go to Home
              </Button>,
              <Button
                key="contact"
                icon={<MailOutlined />}
                onClick={() => (window.location.href = 'mailto:support@lassare.com')}
              >
                Contact Support
              </Button>,
            ]}
          >
            <Paragraph>
              <Text type="secondary">
                Invitation links expire after 7 days. If you need a new invitation, please ask your
                team admin to resend it.
              </Text>
            </Paragraph>
          </Result>
        </Card>
      </div>
    );
  }

  // Success state - show invitation details
  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'center',
        alignItems: 'center',
        minHeight: '100vh',
        padding: '24px',
        backgroundColor: '#f0f2f5',
      }}
    >
      <Card
        style={{ maxWidth: 600, width: '100%' }}
        title={
          <Space>
            <CheckCircleOutlined style={{ color: '#52c41a', fontSize: '24px' }} />
            <Title level={3} style={{ margin: 0 }}>
              You're Invited!
            </Title>
          </Space>
        }
      >
        <Space direction="vertical" size="large" style={{ width: '100%' }}>
          <Alert
            message={`${invitation.inviterEmail} has invited you to join ${invitation.companyName}`}
            type="info"
            showIcon
          />

          <Descriptions bordered column={1} size="small">
            <Descriptions.Item label="Company">{invitation.companyName}</Descriptions.Item>
            <Descriptions.Item label="Email Address">{invitation.email}</Descriptions.Item>
            <Descriptions.Item label="Role">
              <Tag color={invitation.role === 'admin' ? 'gold' : 'blue'}>
                {invitation.role === 'admin' ? 'Admin' : 'Developer'}
              </Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Environment Access">
              <EnvironmentAccessBadges environmentAccess={invitation.environmentAccess} />
            </Descriptions.Item>
            <Descriptions.Item label="Invited By">{invitation.inviterEmail}</Descriptions.Item>
            <Descriptions.Item label="Expires At">
              {formatDateTime(invitation.expiresAt)}
            </Descriptions.Item>
          </Descriptions>

          <Alert
            message="What happens next?"
            description={
              <ul style={{ paddingLeft: '20px', marginBottom: 0 }}>
                <li>Choose a secure password for your account</li>
                <li>Click "Accept & Join Team" to create your account</li>
                <li>You'll be automatically logged in</li>
                <li>Start collaborating with your team immediately</li>
              </ul>
            }
            type="success"
          />

          {error && <Alert message={error} type="error" showIcon closable onClose={() => setError(null)} />}

          <Form
            layout="vertical"
            onFinish={handleAccept}
            disabled={accepting}
            requiredMark="optional"
          >
            <Form.Item
              label="Password"
              name="password"
              rules={[
                { required: true, message: 'Please enter a password' },
                { min: 8, message: 'Password must be at least 8 characters' },
              ]}
            >
              <Input.Password
                size="large"
                prefix={<LockOutlined />}
                placeholder="Choose a secure password (8+ characters)"
                autoComplete="new-password"
              />
            </Form.Item>

            <Form.Item
              label="Confirm Password"
              name="confirmPassword"
              dependencies={['password']}
              rules={[
                { required: true, message: 'Please confirm your password' },
                ({ getFieldValue }) => ({
                  validator(_, value) {
                    if (!value || getFieldValue('password') === value) {
                      return Promise.resolve();
                    }
                    return Promise.reject(new Error('Passwords do not match'));
                  },
                }),
              ]}
            >
              <Input.Password
                size="large"
                prefix={<LockOutlined />}
                placeholder="Re-enter your password"
                autoComplete="new-password"
              />
            </Form.Item>

            <Space style={{ width: '100%', justifyContent: 'flex-end' }}>
              <Button icon={<CloseCircleOutlined />} onClick={handleDecline} disabled={accepting}>
                Decline
              </Button>
              <Button
                type="primary"
                size="large"
                icon={<CheckCircleOutlined />}
                htmlType="submit"
                loading={accepting}
              >
                Accept &amp; Join Team
              </Button>
            </Space>
          </Form>

          <Text
            type="secondary"
            style={{ fontSize: '12px', display: 'block', textAlign: 'center' }}
          >
            By accepting this invitation, you agree to Lassare's Terms of Service and Privacy
            Policy.
          </Text>
        </Space>
      </Card>
    </div>
  );
}

export default function AcceptInvitationPage() {
  return (
    <Suspense
      fallback={
        <div
          style={{
            display: 'flex',
            justifyContent: 'center',
            alignItems: 'center',
            minHeight: '100vh',
          }}
        >
          <Space direction="vertical" align="center">
            <Spin size="large" />
            <Text>Loading...</Text>
          </Space>
        </div>
      }
    >
      <AcceptInvitationContent />
    </Suspense>
  );
}
