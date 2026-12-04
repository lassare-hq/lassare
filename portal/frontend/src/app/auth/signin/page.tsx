/**
 * Sign In Page
 *
 * User authentication form:
 * - Email
 * - Password
 * - Remember me checkbox (optional)
 * - Forgot password link
 * - MFA code entry (when MFA is enabled)
 *
 * After successful signin, redirects to /dashboard
 */

'use client';

import React, { useState, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  Form,
  Input,
  Button,
  Checkbox,
  Alert,
  Card,
  Typography,
  Space,
  Divider,
  message,
} from 'antd';
import { MailOutlined, LockOutlined, SafetyOutlined } from '@ant-design/icons';
import Link from 'next/link';

import { useAuth } from '@/contexts/AuthContext';
import { Logo } from '@/components/Logo';

const { Title, Text } = Typography;

interface SignInFormValues {
  email: string;
  password: string;
  rememberMe: boolean;
}

interface MFAState {
  required: boolean;
  session: string;
  email: string;
}

function SignInContent(): React.JSX.Element {
  const [form] = Form.useForm<SignInFormValues>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { signIn, error, isLoading, clearError } = useAuth();

  const [localError, setLocalError] = useState<string | null>(null);
  const [mfaState, setMfaState] = useState<MFAState | null>(null);
  const [mfaCode, setMfaCode] = useState('');
  const [mfaLoading, setMfaLoading] = useState(false);

  // Get redirect URL from query params (e.g., /auth/signin?redirect=/api-keys)
  // Feature 007: Default to /ask/dashboard for ASK_ONLY_MODE
  const isAskOnlyMode = process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true';
  const defaultRedirect = isAskOnlyMode ? '/ask/dashboard' : '/dashboard';
  const redirectUrl = searchParams?.get('redirect') || defaultRedirect;

  const handleSubmit = async (values: SignInFormValues): Promise<void> => {
    clearError();
    setLocalError(null);

    try {
      // Clear any stale tokens before signin attempt
      localStorage.removeItem('accessToken');
      localStorage.removeItem('refreshToken');
      localStorage.removeItem('cognitoAccessToken');

      // Call signin API
      await signIn(values.email, values.password);

      // Show success message
      message.success('Welcome back!');

      // Redirect to dashboard (or original destination)
      router.push(redirectUrl);
    } catch (err: any) {
      // Check if MFA is required (response contains mfaRequired)
      if (err?.mfaRequired) {
        setMfaState({
          required: true,
          session: err.session,
          email: values.email,
        });
        return;
      }

      // Handle normalized error from API client
      const errorMessage = err?.message || (err instanceof Error ? err.message : String(err));

      // Check for specific error types
      if (errorMessage.includes('not verified')) {
        setLocalError('Email not verified. Please check your email for the verification code.');
      } else if (errorMessage.includes('Invalid email or password') || errorMessage.includes('AUTHENTICATION_FAILED')) {
        setLocalError('Invalid email or password. Please try again.');
      } else {
        setLocalError(errorMessage || 'Sign in failed. Please try again.');
      }
    }
  };

  const handleMfaSubmit = async (): Promise<void> => {
    const code = mfaCode;

    if (!mfaState || code.length !== 6) {
      setLocalError('Please enter a valid 6-digit code');
      return;
    }

    setMfaLoading(true);
    setLocalError(null);

    try {
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/auth/signin/mfa`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: mfaState.email,
          code: code,
          session: mfaState.session,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        const errorMsg = data.detail || data.message || 'MFA verification failed';
        // Check if session expired - need to re-login
        if (errorMsg.includes('session expired') || errorMsg.includes('sign in again')) {
          setLocalError('Session expired. Please sign in again.');
          setTimeout(() => {
            handleBackToLogin();
          }, 2000);
          return;
        }
        throw new Error(errorMsg);
      }

      // Store tokens
      localStorage.setItem('accessToken', data.accessToken);
      localStorage.setItem('refreshToken', data.refreshToken);
      if (data.cognitoAccessToken) {
        localStorage.setItem('cognitoAccessToken', data.cognitoAccessToken);
      }

      message.success('Welcome back!');
      // Use window.location.href to force full page reload
      // This ensures AuthContext re-initializes with the new tokens
      window.location.href = redirectUrl;
    } catch (err: any) {
      setLocalError(err.message || 'Invalid code. Please try again.');
    } finally {
      setMfaLoading(false);
    }
  };

  const handleBackToLogin = (): void => {
    setMfaState(null);
    setMfaCode('');
    setLocalError(null);
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '24px',
        backgroundColor: '#f5f5f5',
      }}
    >
      <div style={{ maxWidth: '480px', width: '100%' }}>
        {/* Lassare Logo */}
        <div style={{ textAlign: 'center', marginBottom: '32px' }}>
          <Logo variant="black" height={48} />
        </div>

        <Card>
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            {/* Header */}
            <div style={{ textAlign: 'center' }}>
              <Title level={2} style={{ marginBottom: '8px' }}>
                {mfaState ? 'Two-Factor Authentication' : 'Welcome Back'}
              </Title>
              <Text type="secondary">
                {mfaState
                  ? 'Enter the 6-digit code from your authenticator app'
                  : 'Sign in to your Lassare account'}
              </Text>
            </div>

          {/* Error Alert */}
          {(error || localError) && (
            <Alert
              message={error || localError}
              type="error"
              showIcon
              closable
              onClose={() => {
                clearError();
                setLocalError(null);
              }}
            />
          )}

          {/* MFA Form */}
          {mfaState ? (
            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              {/* MFA Info Banner */}
              <Alert
                message="Two-Factor Authentication"
                description="Enter the 6-digit code from your authenticator app to complete login."
                type="info"
                showIcon
                icon={<SafetyOutlined />}
              />

              {/* MFA Verification - Simple controlled input */}
              <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                <div>
                  <Text strong style={{ display: 'block', marginBottom: 8 }}>Verification Code</Text>
                  <Input
                    placeholder="123456"
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    onPressEnter={() => mfaCode.length === 6 && handleMfaSubmit()}
                    maxLength={6}
                    size="large"
                    style={{ fontSize: '24px', textAlign: 'center', letterSpacing: '8px' }}
                    autoFocus
                    disabled={mfaLoading}
                  />
                </div>

                <Button
                  type="primary"
                  size="large"
                  loading={mfaLoading}
                  disabled={mfaCode.length !== 6}
                  onClick={handleMfaSubmit}
                  block
                >
                  Verify Code
                </Button>

                <Button type="link" block onClick={handleBackToLogin} disabled={mfaLoading}>
                  Back to Sign In
                </Button>
              </Space>
            </Space>
          ) : (
          /* Sign In Form */
          <Form
            form={form}
            name="signin"
            layout="vertical"
            onFinish={handleSubmit}
            autoComplete="off"
            initialValues={{ rememberMe: false }}
            requiredMark="optional"
          >
            {/* Email */}
            <Form.Item
              name="email"
              label="Email"
              rules={[
                { required: true, message: 'Email is required' },
                { type: 'email', message: 'Please enter a valid email' },
              ]}
            >
              <Input
                prefix={<MailOutlined />}
                placeholder="you@company.com"
                size="large"
                autoComplete="email"
              />
            </Form.Item>

            {/* Password */}
            <Form.Item
              name="password"
              label="Password"
              rules={[{ required: true, message: 'Password is required' }]}
            >
              <Input.Password
                prefix={<LockOutlined />}
                placeholder="Enter your password"
                size="large"
                autoComplete="current-password"
              />
            </Form.Item>

            {/* Remember Me & Forgot Password */}
            <Form.Item style={{ marginBottom: '24px' }}>
              <div
                style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
              >
                <Form.Item name="rememberMe" valuePropName="checked" noStyle>
                  <Checkbox>Remember me</Checkbox>
                </Form.Item>
                <Link href="/auth/forgot-password">Forgot password?</Link>
              </div>
            </Form.Item>

            {/* Submit Button */}
            <Form.Item style={{ marginBottom: 0 }}>
              <Button type="primary" htmlType="submit" size="large" block loading={isLoading}>
                Sign In
              </Button>
            </Form.Item>
          </Form>
          )}

          {!mfaState && (
            <>
              <Divider plain>
                <Text type="secondary">OR</Text>
              </Divider>

              {/* Sign Up Link */}
              <div style={{ textAlign: 'center' }}>
                <Text type="secondary">
                  Don't have an account? <Link href="/auth/signup">Create account</Link>
                </Text>
              </div>

              {/* Verify Email Link (for users who didn't complete verification) */}
              <div style={{ textAlign: 'center' }}>
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  Need to verify your email?{' '}
                  <Link href="/auth/verify-email">Enter verification code</Link>
                </Text>
              </div>
            </>
          )}
        </Space>
      </Card>
      </div>
    </div>
  );
}

export default function SignInPage(): React.JSX.Element {
  return (
    <Suspense fallback={<div>Loading...</div>}>
      <SignInContent />
    </Suspense>
  );
}
