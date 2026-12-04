/**
 * Forgot Password Page
 *
 * Two-step password reset flow:
 * 1. User enters email → receives 6-digit reset code
 * 2. User enters code + new password → password reset complete
 *
 * This component handles both steps in a single page with conditional rendering.
 */

'use client';

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Form, Input, Button, Alert, Card, Typography, Space, message, Steps } from 'antd';
import type { Rule } from 'antd/es/form';
import { MailOutlined, LockOutlined } from '@ant-design/icons';
import Link from 'next/link';

import { api } from '@/services/api-client';
import { Logo } from '@/components/Logo';

const { Title, Text } = Typography;
const { Step } = Steps;

interface ForgotPasswordFormValues {
  email: string;
}

interface ResetPasswordFormValues {
  code: string;
  newPassword: string;
  confirmPassword: string;
}

export default function ForgotPasswordPage(): React.JSX.Element {
  const [forgotForm] = Form.useForm<ForgotPasswordFormValues>();
  const [resetForm] = Form.useForm<ResetPasswordFormValues>();
  const router = useRouter();

  const [currentStep, setCurrentStep] = useState(0); // 0 = enter email, 1 = enter code + new password
  const [email, setEmail] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Step 1: Send reset code
  const handleSendResetCode = async (values: ForgotPasswordFormValues): Promise<void> => {
    setError(null);
    setIsLoading(true);

    try {
      // Call forgot-password API
      await api.forgotPassword(values.email);

      // Store email for step 2
      setEmail(values.email);

      // Show success message
      message.success('Password reset code sent! Check your email.');

      // Move to step 2
      setCurrentStep(1);
    } catch (err) {
      console.error('Forgot password failed:', err);
      const errorMessage =
        err instanceof Error ? err.message : 'Failed to send reset code. Please try again.';
      setError(errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  // Step 2: Reset password with code
  const handleResetPassword = async (values: ResetPasswordFormValues): Promise<void> => {
    setError(null);
    setIsLoading(true);

    try {
      // Call reset-password API
      await api.resetPassword(email, values.code, values.newPassword);

      // Show success message
      message.success('Password reset successfully! You can now sign in.');

      // Redirect to signin page
      setTimeout(() => {
        router.push('/auth/signin');
      }, 1500);
    } catch (err) {
      console.error('Reset password failed:', err);

      const errorMessage =
        err instanceof Error ? err.message : 'Password reset failed. Please try again.';

      // Check for specific error types
      if (errorMessage.includes('Invalid reset code')) {
        setError('Invalid reset code. Please check and try again.');
      } else if (errorMessage.includes('expired')) {
        setError('Reset code has expired. Please request a new one.');
      } else {
        setError(errorMessage);
      }
    } finally {
      setIsLoading(false);
    }
  };

  const validatePassword = (_rule: Rule, value: string): Promise<void> => {
    if (!value) {
      return Promise.reject('Password is required');
    }

    if (value.length < 8) {
      return Promise.reject('Password must be at least 8 characters');
    }

    // Check password strength (AWS Cognito default policy)
    const hasUpperCase = /[A-Z]/.test(value);
    const hasLowerCase = /[a-z]/.test(value);
    const hasNumber = /[0-9]/.test(value);
    const hasSpecialChar = /[^A-Za-z0-9]/.test(value);

    const strengthCount = [hasUpperCase, hasLowerCase, hasNumber, hasSpecialChar].filter(
      Boolean
    ).length;

    if (strengthCount < 3) {
      return Promise.reject(
        'Password must contain at least 3 of: uppercase, lowercase, number, special character'
      );
    }

    return Promise.resolve();
  };

  const validateConfirmPassword = (_rule: Rule, value: string): Promise<void> => {
    const password = resetForm.getFieldValue('newPassword');

    if (value && value !== password) {
      return Promise.reject('Passwords do not match');
    }

    return Promise.resolve();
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
                Reset Password
              </Title>
              <Text type="secondary">
                {currentStep === 0
                  ? 'Enter your email to receive a password reset code'
                  : 'Enter the code and your new password'}
              </Text>
            </div>

          {/* Progress Steps */}
          <Steps current={currentStep} size="small">
            <Step title="Email" />
            <Step title="Reset" />
          </Steps>

          {/* Error Alert */}
          {error && (
            <Alert message={error} type="error" showIcon closable onClose={() => setError(null)} />
          )}

          {/* Step 1: Enter Email */}
          {currentStep === 0 && (
            <Form
              form={forgotForm}
              name="forgot-password"
              layout="vertical"
              onFinish={handleSendResetCode}
              autoComplete="off"
            >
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

              <Form.Item style={{ marginBottom: 0 }}>
                <Button type="primary" htmlType="submit" size="large" block loading={isLoading}>
                  Send Reset Code
                </Button>
              </Form.Item>
            </Form>
          )}

          {/* Step 2: Enter Code + New Password */}
          {currentStep === 1 && (
            <Form
              form={resetForm}
              name="reset-password"
              layout="vertical"
              onFinish={handleResetPassword}
              autoComplete="off"
            >
              {/* Email (read-only display, not a form field) */}
              <div style={{ marginBottom: '24px' }}>
                <label style={{ display: 'block', marginBottom: '8px', fontWeight: 500 }}>Email</label>
                <Input value={email} disabled prefix={<MailOutlined />} size="large" />
              </div>

              {/* Reset Code */}
              <Form.Item
                name="code"
                label="Reset Code"
                rules={[
                  { required: true, message: 'Reset code is required' },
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

              {/* New Password */}
              <Form.Item
                name="newPassword"
                label="New Password"
                rules={[
                  { required: true, message: 'Password is required' },
                  { validator: validatePassword },
                ]}
                hasFeedback
              >
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="Create a strong password"
                  size="large"
                  autoComplete="new-password"
                />
              </Form.Item>

              {/* Confirm Password */}
              <Form.Item
                name="confirmPassword"
                label="Confirm Password"
                dependencies={['newPassword']}
                rules={[
                  { required: true, message: 'Please confirm your password' },
                  { validator: validateConfirmPassword },
                ]}
                hasFeedback
              >
                <Input.Password
                  prefix={<LockOutlined />}
                  placeholder="Re-enter your password"
                  size="large"
                  autoComplete="new-password"
                />
              </Form.Item>

              <Form.Item style={{ marginBottom: 0 }}>
                <Button type="primary" htmlType="submit" size="large" block loading={isLoading}>
                  Reset Password
                </Button>
              </Form.Item>
            </Form>
          )}

          {/* Back to Sign In */}
          <div style={{ textAlign: 'center' }}>
            <Text type="secondary">
              <Link href="/auth/signin">Back to sign in</Link>
            </Text>
          </div>

          {/* Resend Code (only on step 2) */}
          {currentStep === 1 && (
            <div style={{ textAlign: 'center' }}>
              <Button type="link" onClick={() => setCurrentStep(0)} style={{ padding: 0 }}>
                Didn't receive the code? Try again
              </Button>
            </div>
          )}
        </Space>
      </Card>
      </div>
    </div>
  );
}
