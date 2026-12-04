'use client';

/**
 * Admin Login Content Component
 *
 * Client component containing the actual login form UI.
 * Separated from page.tsx to allow metadata export from server component.
 *
 * Features:
 * - Email and password login form (Ant Design)
 * - Integration with admin Cognito user pool via backend API
 * - Stores admin JWT token in localStorage
 * - Redirects to /admin/dashboard on successful login
 * - Error handling with user-friendly messages
 *
 * Security:
 * - Separate from customer portal authentication
 * - Only @lassare.com and @stooj.co emails accepted
 * - JWT tokens with admin roles (viewer/operator/superadmin)
 * - Auto-redirect if already authenticated
 */

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Form, Input, Button, Card, Typography, Space, Alert, message, Tag } from 'antd';
import { UserOutlined, LockOutlined, LoginOutlined } from '@ant-design/icons';
import { Logo } from '@/components/Logo';

const { Title, Text, Paragraph } = Typography;

interface LoginFormValues {
  email: string;
  password: string;
}

export default function AdminLoginContent() {
  const router = useRouter();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [challengeSession, setChallengeSession] = useState<string | null>(null);
  const [challengeType, setChallengeType] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string>('');
  const [qrCodeUrl, setQrCodeUrl] = useState<string | null>(null);
  const [totpSecret, setTotpSecret] = useState<string | null>(null);

  // Auto-redirect if already authenticated
  useEffect(() => {
    const adminToken = localStorage.getItem('admin_token');
    if (adminToken) {
      // Validate token format quickly (full validation in AdminLayout)
      const tokenParts = adminToken.split('.');
      if (tokenParts.length === 3) {
        try {
          const payload = JSON.parse(atob(tokenParts[1].replace(/-/g, '+').replace(/_/g, '/')));
          const now = Math.floor(Date.now() / 1000);

          // If token not expired, redirect to dashboard
          if (payload.exp && payload.exp > now) {
            router.push('/admin/dashboard');
          }
        } catch {
          // Invalid token, continue to login
          localStorage.removeItem('admin_token');
        }
      }
    }
  }, [router]);

  const handlePasswordChange = async (values: { newPassword: string }) => {
    setLoading(true);
    setError(null);

    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/admin/auth/challenge`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          email: userEmail,
          session: challengeSession,
          newPassword: values.newPassword,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.detail || 'Failed to set new password. Please try again.');
        return;
      }

      // Check if another challenge is required (e.g., MFA_SETUP)
      if (data.challenge) {
        setChallengeSession(data.session);
        setChallengeType(data.challenge);

        // If MFA_SETUP, call the setup endpoint
        if (data.challenge === 'MFA_SETUP') {
          await handleMFASetup(data.session);
        }

        message.info(data.message || 'Additional authentication step required');
        return;
      }

      // Store admin tokens
      localStorage.setItem('admin_token', data.id_token);
      localStorage.setItem('admin_access_token', data.access_token);
      localStorage.setItem('admin_refresh_token', data.refresh_token);

      message.success('Password changed successfully!');
      router.push('/admin/dashboard');
    } catch (error) {
      console.error('Password change error:', error);
      setError('Network error. Please check your connection and try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleMFASetup = async (session: string) => {
    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/admin/auth/mfa/setup`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          session,
          email: userEmail,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.detail || 'Failed to set up MFA. Please try again.');
        return;
      }

      // Store QR code and secret for display
      setQrCodeUrl(data.qrCodeUrl);
      setTotpSecret(data.secret);
      setChallengeSession(data.session);
    } catch (error) {
      console.error('MFA setup error:', error);
      setError('Network error during MFA setup. Please check your connection and try again.');
    }
  };

  const handleMFAVerify = async (values: { code: string }) => {
    setLoading(true);
    setError(null);

    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/admin/auth/mfa/verify`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          session: challengeSession,
          code: values.code,
          email: userEmail,
          challenge_type: challengeType || 'MFA_SETUP',
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.detail || 'Invalid verification code. Please try again.');
        return;
      }

      // Store admin tokens
      localStorage.setItem('admin_token', data.idToken || data.id_token);
      localStorage.setItem('admin_access_token', data.accessToken || data.access_token);
      localStorage.setItem('admin_refresh_token', data.refreshToken || data.refresh_token);

      // Show appropriate success message based on challenge type
      if (challengeType === 'SOFTWARE_TOKEN_MFA') {
        message.success('Login successful!');
      } else {
        message.success('MFA enabled successfully!');
      }
      router.push('/admin/dashboard');
    } catch (error) {
      console.error('MFA verification error:', error);
      setError('Network error. Please check your connection and try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleLogin = async (values: LoginFormValues) => {
    setLoading(true);
    setError(null);

    try {
      // Call admin login API
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/admin/auth/login`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          email: values.email,
          password: values.password,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        // Handle API errors
        if (response.status === 401) {
          setError('Invalid email or password. Please try again.');
        } else if (response.status === 403) {
          setError(data.detail || 'Access denied. Please contact Lassare IT support.');
        } else if (response.status === 429) {
          setError('Too many login attempts. Please try again later.');
        } else {
          setError(data.detail || 'Login failed. Please try again.');
        }
        return;
      }

      // Check if Cognito returned a challenge (e.g., NEW_PASSWORD_REQUIRED, MFA_SETUP)
      if (data.challenge) {
        setChallengeSession(data.session);
        setChallengeType(data.challenge);
        setUserEmail(values.email);

        // If MFA_SETUP, call the setup endpoint
        if (data.challenge === 'MFA_SETUP') {
          await handleMFASetup(data.session);
        }

        message.info(data.message || 'Additional authentication step required');
        return;
      }

      // Store admin token in localStorage (ID token for API authentication)
      localStorage.setItem('admin_token', data.id_token);
      localStorage.setItem('admin_access_token', data.access_token);
      localStorage.setItem('admin_refresh_token', data.refresh_token);

      // Show success message
      message.success(`Welcome back, ${data.admin_email}!`);

      // Redirect to admin dashboard
      router.push('/admin/dashboard');
    } catch (error) {
      console.error('Login error:', error);
      setError('Network error. Please check your connection and try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
        padding: '24px',
      }}
    >
      <div style={{ maxWidth: '450px', width: '100%' }}>
        {/* Lassare Logo */}
        <div style={{ textAlign: 'center', marginBottom: '32px' }}>
          <Logo variant="white" height={48} />
        </div>

        <Card
          style={{
            boxShadow: '0 10px 40px rgba(0,0,0,0.2)',
          }}
        >
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            {/* Header */}
            <div style={{ textAlign: 'center' }}>
              <Title level={2} style={{ marginBottom: '8px' }}>
                Admin Portal
              </Title>
              <Space size={8}>
                <Text type="secondary">
                  Sign in to access the backoffice
                </Text>
                <Tag color="purple">Staff Only</Tag>
              </Space>
            </div>

          {/* Error Alert */}
          {error && (
            <Alert
              message="Login Failed"
              description={error}
              type="error"
              showIcon
              closable
              onClose={() => setError(null)}
            />
          )}

          {/* Info Banner */}
          {!challengeSession && (
            <Alert
              message="Lassare Staff Only"
              description="This login is for Lassare staff members only. Customer portal users should visit the customer portal."
              type="info"
              showIcon
            />
          )}

          {/* Password Change Required Banner */}
          {challengeSession && challengeType === 'NEW_PASSWORD_REQUIRED' && (
            <Alert
              message="Password Change Required"
              description="This is your first login. Please set a new password to continue."
              type="warning"
              showIcon
            />
          )}

          {/* MFA Setup Banner */}
          {challengeSession && challengeType === 'MFA_SETUP' && (
            <Alert
              message="Two-Factor Authentication Required"
              description="Scan the QR code with your authenticator app (Google Authenticator, Authy, 1Password, etc.) and enter the 6-digit code."
              type="warning"
              showIcon
            />
          )}

          {/* MFA Verification Banner */}
          {challengeSession && challengeType === 'SOFTWARE_TOKEN_MFA' && (
            <Alert
              message="Two-Factor Authentication"
              description="Enter the 6-digit code from your authenticator app to complete login."
              type="info"
              showIcon
            />
          )}

          {/* Login Form or Password Change Form or MFA Setup Form */}
          {!challengeSession ? (
            // Login Form
            <Form
              form={form}
              name="admin-login"
              onFinish={handleLogin}
              layout="vertical"
              size="large"
              autoComplete="off"
            >
              <Form.Item
                label="Email"
                name="email"
                rules={[
                  { required: true, message: 'Please enter your email' },
                  { type: 'email', message: 'Please enter a valid email' },
                ]}
              >
                <Input prefix={<UserOutlined />} placeholder="you@lassare.com" />
              </Form.Item>

              <Form.Item
                label="Password"
                name="password"
                rules={[{ required: true, message: 'Please enter your password' }]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="Password" />
              </Form.Item>

              <Form.Item style={{ marginBottom: 0 }}>
                <Button
                  type="primary"
                  htmlType="submit"
                  loading={loading}
                  icon={<LoginOutlined />}
                  block
                >
                  Sign In
                </Button>
              </Form.Item>
            </Form>
          ) : challengeType === 'NEW_PASSWORD_REQUIRED' ? (
            // Password Change Form
            <Form
              form={form}
              name="password-change"
              onFinish={handlePasswordChange}
              layout="vertical"
              size="large"
              autoComplete="off"
            >
              <Form.Item
                label="New Password"
                name="newPassword"
                rules={[
                  { required: true, message: 'Please enter a new password' },
                  { min: 8, message: 'Password must be at least 8 characters' },
                  {
                    pattern: /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])/,
                    message: 'Password must contain uppercase, lowercase, number, and special character',
                  },
                ]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="New password" />
              </Form.Item>

              <Form.Item
                label="Confirm New Password"
                name="confirmPassword"
                dependencies={['newPassword']}
                rules={[
                  { required: true, message: 'Please confirm your password' },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue('newPassword') === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error('Passwords do not match'));
                    },
                  }),
                ]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="Confirm password" />
              </Form.Item>

              <Form.Item style={{ marginBottom: 0 }}>
                <Button type="primary" htmlType="submit" loading={loading} block>
                  Set New Password
                </Button>
              </Form.Item>
            </Form>
          ) : challengeType === 'MFA_SETUP' ? (
            // MFA Setup Form
            <div>
              {qrCodeUrl && (
                <div style={{ textAlign: 'center', marginBottom: '24px' }}>
                  <div
                    style={{
                      display: 'inline-block',
                      padding: '16px',
                      background: 'white',
                      border: '2px solid #f0f0f0',
                      borderRadius: '8px',
                    }}
                  >
                    <img
                      src={`https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(qrCodeUrl)}`}
                      alt="MFA QR Code"
                      style={{ display: 'block' }}
                    />
                  </div>
                  <Paragraph style={{ marginTop: '16px', fontSize: '12px' }}>
                    <Text type="secondary">
                      Manual entry code: <Text code copyable>{totpSecret}</Text>
                    </Text>
                  </Paragraph>
                </div>
              )}

              <Form
                form={form}
                name="mfa-verify"
                onFinish={handleMFAVerify}
                layout="vertical"
                size="large"
                autoComplete="off"
              >
                <Form.Item
                  label="Verification Code"
                  name="code"
                  rules={[
                    { required: true, message: 'Please enter the 6-digit code from your authenticator app' },
                    { len: 6, message: 'Code must be exactly 6 digits' },
                    { pattern: /^\d{6}$/, message: 'Code must be 6 digits' },
                  ]}
                >
                  <Input
                    placeholder="123456"
                    maxLength={6}
                    style={{ fontSize: '24px', textAlign: 'center', letterSpacing: '8px' }}
                  />
                </Form.Item>

                <Form.Item style={{ marginBottom: 0 }}>
                  <Button type="primary" htmlType="submit" loading={loading} block>
                    Verify and Enable MFA
                  </Button>
                </Form.Item>
              </Form>
            </div>
          ) : challengeType === 'SOFTWARE_TOKEN_MFA' ? (
            // MFA Verification Form (for users with MFA already enabled)
            <div>
              <Paragraph style={{ textAlign: 'center', marginBottom: '24px' }}>
                <Text type="secondary">
                  Enter the 6-digit code from your authenticator app to continue.
                </Text>
              </Paragraph>

              <Form
                form={form}
                name="mfa-login"
                onFinish={handleMFAVerify}
                layout="vertical"
                size="large"
                autoComplete="off"
              >
                <Form.Item
                  label="Verification Code"
                  name="code"
                  rules={[
                    { required: true, message: 'Please enter the 6-digit code from your authenticator app' },
                    { len: 6, message: 'Code must be exactly 6 digits' },
                    { pattern: /^\d{6}$/, message: 'Code must be 6 digits' },
                  ]}
                >
                  <Input
                    placeholder="123456"
                    maxLength={6}
                    style={{ fontSize: '24px', textAlign: 'center', letterSpacing: '8px' }}
                    autoFocus
                  />
                </Form.Item>

                <Form.Item style={{ marginBottom: 0 }}>
                  <Button type="primary" htmlType="submit" loading={loading} block>
                    Verify Code
                  </Button>
                </Form.Item>
              </Form>
            </div>
          ) : null}
        </Space>
      </Card>

      {/* Footer Text */}
      <div style={{ textAlign: 'center', marginTop: '24px' }}>
        <Text style={{ color: 'rgba(255,255,255,0.8)' }}>
          Need help? Contact IT support at support@lassare.com
        </Text>
      </div>
    </div>
    </div>
  );
}
