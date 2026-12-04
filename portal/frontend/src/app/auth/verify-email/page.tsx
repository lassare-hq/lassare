/**
 * Email Verification Page
 *
 * After signup, users receive a 6-digit verification code via email.
 * This page allows them to enter the code and verify their email.
 *
 * Features:
 * - 6-digit code input (with auto-focus and auto-submit)
 * - Resend code button (with cooldown timer)
 * - Auto-redirect to signin after successful verification
 */

'use client';

import React, { useState, useEffect, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Form, Input, Button, Alert, Card, Typography, Space, message } from 'antd';
import { MailOutlined } from '@ant-design/icons';
import Link from 'next/link';

import { api } from '@/services/api-client';
import { Logo } from '@/components/Logo';

const { Title, Text } = Typography;

interface VerifyEmailFormValues {
  email: string;
  code: string;
}

function VerifyEmailContent(): React.JSX.Element {
  const [form] = Form.useForm<VerifyEmailFormValues>();
  const router = useRouter();
  const searchParams = useSearchParams();

  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resendCooldown, setResendCooldown] = useState(0);

  // Pre-fill email from query params (e.g., /auth/verify-email?email=user@example.com)
  const emailFromUrl = searchParams?.get('email') || '';

  useEffect(() => {
    if (emailFromUrl) {
      form.setFieldsValue({ email: emailFromUrl });
    }
  }, [emailFromUrl, form]);

  // Resend cooldown timer
  useEffect(() => {
    if (resendCooldown > 0) {
      const timer = setTimeout(() => setResendCooldown(resendCooldown - 1), 1000);
      return () => clearTimeout(timer);
    }
  }, [resendCooldown]);

  const handleSubmit = async (values: VerifyEmailFormValues): Promise<void> => {
    setError(null);
    setIsLoading(true);

    try {
      // Call verify-email API
      await api.verifyEmail(values.email, values.code);

      // Show success message
      message.success('Email verified successfully! You can now sign in.');

      // Redirect to signin page
      setTimeout(() => {
        router.push('/auth/signin');
      }, 1500);
    } catch (err) {
      console.error('Email verification failed:', err);

      const errorMessage =
        err instanceof Error ? err.message : 'Verification failed. Please try again.';

      // Check for specific error types
      if (errorMessage.includes('Invalid verification code')) {
        setError('Invalid verification code. Please check and try again.');
      } else if (errorMessage.includes('expired')) {
        setError('Verification code has expired. Please request a new one.');
      } else {
        setError(errorMessage);
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleResendCode = async (): Promise<void> => {
    const email = form.getFieldValue('email');

    if (!email) {
      message.error('Please enter your email address');
      return;
    }

    setError(null);

    try {
      // Call resend verification code API
      await api.resendVerificationCode(email);

      // Show success message
      message.success('Verification code sent! Check your email.');

      // Start cooldown (60 seconds)
      setResendCooldown(60);
    } catch (err) {
      console.error('Resend verification code failed:', err);
      const errorMessage =
        err instanceof Error
          ? err.message
          : 'Failed to resend verification code. Please try again.';
      setError(errorMessage);
    }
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
                Verify Your Email
              </Title>
              <Text type="secondary">
                We sent a 6-digit verification code to your email.
                <br />
                Please enter it below to activate your account.
              </Text>
            </div>

          {/* Error Alert */}
          {error && (
            <Alert message={error} type="error" showIcon closable onClose={() => setError(null)} />
          )}

          {/* Verify Email Form */}
          <Form
            form={form}
            name="verify-email"
            layout="vertical"
            onFinish={handleSubmit}
            autoComplete="off"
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

            {/* Verification Code */}
            <Form.Item
              name="code"
              label="Verification Code"
              rules={[
                { required: true, message: 'Verification code is required' },
                { len: 6, message: 'Code must be 6 digits' },
                { pattern: /^[0-9]{6}$/, message: 'Code must be 6 digits' },
              ]}
            >
              <Input
                placeholder="123456"
                size="large"
                maxLength={6}
                autoComplete="off"
                style={{ fontSize: '24px', letterSpacing: '8px', textAlign: 'center' }}
              />
            </Form.Item>

            {/* Submit Button */}
            <Form.Item style={{ marginBottom: '16px' }}>
              <Button type="primary" htmlType="submit" size="large" block loading={isLoading}>
                Verify Email
              </Button>
            </Form.Item>

            {/* Resend Code Button */}
            <Form.Item style={{ marginBottom: 0 }}>
              <Button type="link" block onClick={handleResendCode} disabled={resendCooldown > 0}>
                {resendCooldown > 0
                  ? `Resend code in ${resendCooldown}s`
                  : "Didn't receive the code? Resend"}
              </Button>
            </Form.Item>
          </Form>

          {/* Back to Sign In */}
          <div style={{ textAlign: 'center' }}>
            <Text type="secondary">
              <Link href="/auth/signin">Back to sign in</Link>
            </Text>
          </div>
        </Space>
      </Card>
      </div>
    </div>
  );
}

export default function VerifyEmailPage(): React.JSX.Element {
  return (
    <Suspense fallback={<div>Loading...</div>}>
      <VerifyEmailContent />
    </Suspense>
  );
}
