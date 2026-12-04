/**
 * Sign Up Page
 *
 * New company registration form:
 * - Email
 * - Password (with strength indicator)
 * - Company name
 * - Terms acceptance checkbox
 * - Cloudflare Turnstile captcha
 *
 * After successful signup, redirects to /auth/verify-email
 * with email as query parameter.
 */

'use client';

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useRouter } from 'next/navigation';
import { Form, Input, Button, Checkbox, Alert, Card, Typography, Space, message } from 'antd';
import type { Rule } from 'antd/es/form';
import { MailOutlined, LockOutlined, TeamOutlined, UserOutlined } from '@ant-design/icons';
import Link from 'next/link';
import Script from 'next/script';

import { useAuth } from '@/contexts/AuthContext';
import { Logo } from '@/components/Logo';
import { LEGAL_URLS, SIGNUP_PAUSED, WEBSITE_BASE_URL } from '@/lib/constants';

const { Title, Text } = Typography;

// Turnstile site key from environment (or test key as fallback)
const TURNSTILE_SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || '1x00000000000000000000AA';

// Declare turnstile global type
declare global {
  interface Window {
    turnstile?: {
      render: (container: string | HTMLElement, options: Record<string, unknown>) => string;
      reset: (widgetId?: string) => void;
      getResponse: (widgetId?: string) => string | undefined;
      remove: (widgetId: string) => void;
    };
  }
}

// Signup type options
type SignupType = 'solo' | 'team';

interface SignUpFormValues {
  email: string;
  password: string;
  confirmPassword: string;
  signupType: SignupType;
  companyName?: string;
  fullName?: string;
  marketingConsent: boolean;
}

// Generate workspace name preview - prioritize fullName over email
function generateWorkspacePreview(email: string, fullName?: string): string {
  // If fullName provided, use first name
  if (fullName && fullName.trim()) {
    const firstName = fullName.trim().split(/\s+/)[0];
    const cleaned = firstName.replace(/[^a-zA-Z\u00C0-\u024F]/g, ''); // Keep accented chars
    if (cleaned) {
      const name = cleaned.charAt(0).toUpperCase() + cleaned.slice(1).toLowerCase();
      return `${name}'s Workspace`;
    }
  }

  // Fall back to email-based generation
  if (!email || !email.includes('@')) return "Your Workspace";
  const localPart = email.split('@')[0];
  const namePart = localPart.split(/[._\-+]/)[0];
  const cleaned = namePart.replace(/[^a-zA-Z]/g, '');
  if (!cleaned) return "My Workspace";
  const name = cleaned.charAt(0).toUpperCase() + cleaned.slice(1).toLowerCase();
  return `${name}'s Workspace`;
}

function SignUpForm(): React.JSX.Element {
  const [form] = Form.useForm<SignUpFormValues>();
  const router = useRouter();
  const { signUp, error, isLoading, clearError } = useAuth();

  const [localError, setLocalError] = useState<string | null>(null);
  const [turnstileToken, setTurnstileToken] = useState<string | null>(null);
  const [turnstileLoaded, setTurnstileLoaded] = useState(false);
  const turnstileWidgetId = useRef<string | null>(null);
  const turnstileContainerRef = useRef<HTMLDivElement>(null);

  // Track signup type, email, and fullName for workspace preview
  // In ASK_ONLY_MODE, default to solo (no team option)
  const isAskOnlyMode = process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true';
  const [signupType, setSignupType] = useState<SignupType | null>(isAskOnlyMode ? 'solo' : null);
  const [emailValue, setEmailValue] = useState<string>('');
  const [fullNameValue, setFullNameValue] = useState<string>('');

  // Render Turnstile widget when script loads
  const renderTurnstile = useCallback(() => {
    if (window.turnstile && turnstileContainerRef.current && !turnstileWidgetId.current) {
      turnstileWidgetId.current = window.turnstile.render(turnstileContainerRef.current, {
        sitekey: TURNSTILE_SITE_KEY,
        callback: (token: string) => {
          setTurnstileToken(token);
        },
        'error-callback': () => {
          setTurnstileToken(null);
        },
        'expired-callback': () => {
          setTurnstileToken(null);
        },
        theme: 'light',
        appearance: 'interaction-only',
      });
    }
  }, []);

  // Initialize Turnstile after script loads
  useEffect(() => {
    if (turnstileLoaded) {
      renderTurnstile();
    }
  }, [turnstileLoaded, renderTurnstile]);

  // Reset Turnstile on error
  const resetTurnstile = useCallback(() => {
    if (window.turnstile && turnstileWidgetId.current) {
      window.turnstile.reset(turnstileWidgetId.current);
      setTurnstileToken(null);
    }
  }, []);

  const handleSubmit = async (values: SignUpFormValues): Promise<void> => {
    clearError();
    setLocalError(null);

    try {
      // Determine company name based on signup type
      // For solo, pass undefined - backend will auto-generate
      const companyName = values.signupType === 'team' ? values.companyName : undefined;

      // Call signup API with all parameters including signupType and fullName
      // Legal agreements (terms, privacy, dpa) are implicitly accepted by clicking Create Account
      await signUp(
        values.email,
        values.password,
        companyName,
        true,  // acceptTerms - implied by clicking Create Account
        true,  // acceptPrivacy - implied by clicking Create Account
        true,  // acceptDpa - implied by clicking Create Account
        values.marketingConsent,
        turnstileToken || undefined,
        values.signupType,
        values.fullName
      );

      // Show success message
      message.success('Account created! Please check your email for verification code.');

      // Redirect to email verification page
      router.push(`/auth/verify-email?email=${encodeURIComponent(values.email)}`);
    } catch (err) {
      console.error('Signup failed:', err);
      const errorMessage = err instanceof Error ? err.message : 'Signup failed. Please try again.';
      setLocalError(errorMessage);
      // Reset Turnstile so user can retry
      resetTurnstile();
    }
  };

  const validatePassword = (_rule: Rule, value: string): Promise<void> => {
    if (!value) {
      return Promise.reject('Password is required');
    }

    if (value.length < 8) {
      return Promise.reject('Password must be at least 8 characters');
    }

    // Password complexity requirements
    // Must have: uppercase, lowercase, number, special character
    const hasUpperCase = /[A-Z]/.test(value);
    const hasLowerCase = /[a-z]/.test(value);
    const hasNumber = /[0-9]/.test(value);
    const hasSpecialChar = /[^A-Za-z0-9]/.test(value);

    if (!hasUpperCase) {
      return Promise.reject('Password must contain at least one uppercase letter');
    }
    if (!hasLowerCase) {
      return Promise.reject('Password must contain at least one lowercase letter');
    }
    if (!hasNumber) {
      return Promise.reject('Password must contain at least one number');
    }
    if (!hasSpecialChar) {
      return Promise.reject('Password must contain at least one special character');
    }

    return Promise.resolve();
  };

  const validateConfirmPassword = (_rule: Rule, value: string): Promise<void> => {
    const password = form.getFieldValue('password');

    if (value && value !== password) {
      return Promise.reject('Passwords do not match');
    }

    return Promise.resolve();
  };

  return (
    <>
      {/* Load Turnstile script */}
      <Script
        src="https://challenges.cloudflare.com/turnstile/v0/api.js"
        onLoad={() => setTurnstileLoaded(true)}
        strategy="afterInteractive"
      />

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
                  Create Account
                </Title>
                <Text type="secondary">Get started with Lassare Customer Portal</Text>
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

            {/* Sign Up Form */}
            <Form
              form={form}
              name="signup"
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
                  onChange={(e) => setEmailValue(e.target.value)}
                />
              </Form.Item>

              {/* Signup Type Selector (hidden in ASK_ONLY_MODE - solo only) */}
              {isAskOnlyMode ? (
                <Form.Item name="signupType" initialValue="solo" hidden>
                  <Input type="hidden" />
                </Form.Item>
              ) : (
                <Form.Item
                  name="signupType"
                  label="I'm signing up for"
                  rules={[{ required: true, message: 'Please select an option' }]}
                >
                  <div style={{ display: 'flex', gap: '12px' }}>
                    <Button
                      type={signupType === 'solo' ? 'primary' : 'default'}
                      icon={<UserOutlined />}
                      size="large"
                      style={{ flex: 1, height: 'auto', padding: '12px', whiteSpace: 'normal' }}
                      onClick={() => {
                        setSignupType('solo');
                        form.setFieldValue('signupType', 'solo');
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 500 }}>Just myself</div>
                        <div style={{ fontSize: '12px', opacity: 0.7 }}>Solo developer</div>
                      </div>
                    </Button>
                    <Button
                      type={signupType === 'team' ? 'primary' : 'default'}
                      icon={<TeamOutlined />}
                      size="large"
                      style={{ flex: 1, height: 'auto', padding: '12px', whiteSpace: 'normal' }}
                      onClick={() => {
                        setSignupType('team');
                        form.setFieldValue('signupType', 'team');
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 500 }}>A team</div>
                        <div style={{ fontSize: '12px', opacity: 0.7 }}>Team or company</div>
                      </div>
                    </Button>
                  </div>
                </Form.Item>
              )}

              {/* Company Name - only shown for team signup */}
              {signupType === 'team' && (
                <Form.Item
                  name="companyName"
                  label="Company Name"
                  rules={[
                    { required: true, message: 'Company name is required' },
                    { min: 1, max: 100, message: 'Company name must be 1-100 characters' },
                  ]}
                >
                  <Input
                    prefix={<TeamOutlined />}
                    placeholder="Acme Inc."
                    size="large"
                    autoComplete="organization"
                  />
                </Form.Item>
              )}

              {/* Workspace name preview for solo signup */}
              {signupType === 'solo' && (
                <div style={{
                  marginBottom: 24,
                  padding: '12px 16px',
                  background: '#f6ffed',
                  border: '1px solid #b7eb8f',
                  borderRadius: 6
                }}>
                  <Text type="secondary">Your workspace will be called:</Text>
                  <div style={{ fontWeight: 500, marginTop: 4 }}>
                    {generateWorkspacePreview(emailValue, fullNameValue)}
                  </div>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {fullNameValue ? 'Based on your name' : 'Enter your name below to personalize it'}
                  </Text>
                </div>
              )}

              {/* Optional Full Name - updates workspace preview in real-time */}
              <Form.Item
                name="fullName"
                label="Your Name"
                rules={[
                  { max: 100, message: 'Name must be at most 100 characters' },
                ]}
              >
                <Input
                  prefix={<UserOutlined />}
                  placeholder="John Doe (optional)"
                  size="large"
                  autoComplete="name"
                  onChange={(e) => setFullNameValue(e.target.value)}
                />
              </Form.Item>

              {/* Password */}
              <Form.Item
                name="password"
                label="Password"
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
                dependencies={['password']}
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

              {/* Marketing Consent (optional - explicit checkbox required by GDPR) */}
              <Form.Item
                name="marketingConsent"
                valuePropName="checked"
                initialValue={false}
                style={{ marginBottom: 16 }}
              >
                <Checkbox>
                  <Text type="secondary">(Optional)</Text> Keep me updated on product news and tips
                </Checkbox>
              </Form.Item>

              {/* Legal Agreement Notice */}
              <Text type="secondary" style={{ display: 'block', textAlign: 'center', marginBottom: 12, fontSize: 13 }}>
                By clicking Create Account, you agree to our{' '}
                <Link href={LEGAL_URLS.terms} target="_blank" rel="noopener noreferrer">
                  Terms of Service
                </Link>
                ,{' '}
                <Link href={LEGAL_URLS.privacy} target="_blank" rel="noopener noreferrer">
                  Privacy Policy
                </Link>
                , and{' '}
                <Link href={LEGAL_URLS.dpa} target="_blank" rel="noopener noreferrer">
                  Data Processing Agreement
                </Link>
              </Text>

              {/* Turnstile Captcha Widget (invisible unless challenge needed) */}
              <div ref={turnstileContainerRef} style={{ display: 'flex', justifyContent: 'center', marginBottom: 8 }} />

              {/* Submit Button */}
              <Form.Item style={{ marginBottom: 0 }}>
                <Button type="primary" htmlType="submit" size="large" block loading={isLoading}>
                  Create Account
                </Button>
              </Form.Item>
            </Form>

            {/* Sign In Link */}
            <div style={{ textAlign: 'center' }}>
              <Text type="secondary">
                Already have an account? <Link href="/auth/signin">Sign in</Link>
              </Text>
            </div>
          </Space>
        </Card>
        </div>
      </div>
    </>
  );
}

function SignUpPaused(): React.JSX.Element {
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
        <div style={{ textAlign: 'center', marginBottom: '32px' }}>
          <Logo variant="black" height={48} />
        </div>
        <Card>
          <Space direction="vertical" size="middle" style={{ width: '100%', textAlign: 'center' }}>
            <Title level={2} style={{ marginBottom: 0 }}>
              Coming back soon
            </Title>
            <Text type="secondary">
              We&apos;re preparing the next version of Lassare and new signups are paused for now.
            </Text>
            <Text type="secondary">
              Want to hear when we&apos;re back? Email us at{' '}
              <a href="mailto:hello@lassare.com?subject=Notify%20me%20when%20Lassare%20is%20back">
                hello@lassare.com
              </a>
              .
            </Text>
            <Space style={{ justifyContent: 'center', width: '100%' }}>
              <Link href="/auth/signin">Sign in</Link>
              <span>·</span>
              <a href={WEBSITE_BASE_URL}>lassare.com</a>
            </Space>
          </Space>
        </Card>
      </div>
    </div>
  );
}

export default function SignUpPage(): React.JSX.Element {
  return SIGNUP_PAUSED ? <SignUpPaused /> : <SignUpForm />;
}
