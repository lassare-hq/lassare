/**
 * Ask Settings Page
 *
 * Feature 007: ASK_ONLY_MODE - Simplified settings for Ask product
 *
 * Shows:
 * - Account closure (Danger Zone)
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import {
  Card,
  Button,
  Typography,
  Space,
  Spin,
  Alert,
  Switch,
  Input,
  Form,
  Divider,
} from 'antd';
import { App } from 'antd';
import {
  SettingOutlined,
  WarningOutlined,
  DeleteOutlined,
  CheckCircleOutlined,
  ExclamationCircleOutlined,
  MailOutlined,
} from '@ant-design/icons';
import Link from 'next/link';

import { useAuth } from '@/contexts/AuthContext';

// For Ask mode (solo accounts), admins can close accounts
// Full portal uses isOwner() but solo users are typically their own admin
import api from '@/services/api-client';
import { notifyClosureStatusChanged } from '@/components/PendingClosureBanner';

const { Title, Text, Paragraph } = Typography;

interface CompanyData {
  companyId: string;
  companyName: string;
  status: string;
  closureRequestedAt?: string;
  closureEffectiveAt?: string;
  daysUntilDeletion?: number;
  marketingConsent?: boolean;
  marketingEmail?: string;
}

export default function AskSettingsPage(): React.JSX.Element {
  const { isAdmin, user } = useAuth();
  const { message, modal } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [company, setCompany] = useState<CompanyData | null>(null);
  const [cancellingClosure, setCancellingClosure] = useState(false);

  const canCloseAccount = isAdmin();
  const canEdit = isAdmin();

  // Track marketing consent state for conditional email field
  const marketingConsent = Form.useWatch('marketingConsent', form);

  const fetchCompanyData = useCallback(async () => {
    setLoading(true);
    try {
      const response = await api.get<CompanyData>('/companies/me');
      const data = response.data;
      setCompany(data);
      form.setFieldsValue({
        marketingConsent: data.marketingConsent ?? false,
        marketingEmail: data.marketingEmail || '',
      });
    } catch (error) {
      console.error('Failed to fetch company data:', error);
    } finally {
      setLoading(false);
    }
  }, [form]);

  const handleSaveMarketing = async (values: { marketingConsent: boolean; marketingEmail: string }) => {
    if (!company) return;

    setSaving(true);
    try {
      await api.put(`/companies/${company.companyId}`, {
        marketingConsent: values.marketingConsent,
        marketingEmail: values.marketingConsent ? values.marketingEmail : '',
      });
      message.success('Marketing preferences saved');
      await fetchCompanyData();
    } catch (error: any) {
      console.error('Failed to save marketing preferences:', error);
      message.error(error.response?.data?.message || 'Failed to save marketing preferences');
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    fetchCompanyData();
  }, [fetchCompanyData]);

  const handleCancelClosure = async () => {
    setCancellingClosure(true);
    try {
      await api.post('/companies/me/cancel-closure');
      message.success('Account closure cancelled. Your account is now active.');
      notifyClosureStatusChanged();
      fetchCompanyData();
    } catch (error: any) {
      console.error('Failed to cancel closure:', error);
      const errorMessage = error.response?.data?.message || 'Failed to cancel account closure';
      message.error(errorMessage);
    } finally {
      setCancellingClosure(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0' }}>
        <Spin size="large" />
      </div>
    );
  }

  const isPendingClosure = company?.status === 'pending_closure';

  return (
    <div style={{ paddingBottom: 48 }}>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Header */}
        <div>
          <Title level={2} style={{ marginBottom: 8 }}>
            <SettingOutlined style={{ marginRight: 12 }} />
            Settings
          </Title>
          <Paragraph type="secondary" style={{ fontSize: 16, margin: 0 }}>
            Manage your account settings
          </Paragraph>
        </div>

        {/* Account Information */}
        <Card title="Account">
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div>
              <Text type="secondary">Company Name</Text>
              <br />
              <Text strong>{company?.companyName || 'Unknown'}</Text>
            </div>
            <div>
              <Text type="secondary">Company ID</Text>
              <br />
              <Text code copyable style={{ fontSize: 12 }}>{company?.companyId || 'Unknown'}</Text>
            </div>
          </Space>
        </Card>

        {/* Marketing Preferences (GDPR compliance) */}
        <Card title="Marketing Preferences">
          <Form
            form={form}
            layout="vertical"
            onFinish={handleSaveMarketing}
            initialValues={{ marketingConsent: false, marketingEmail: '' }}
          >
            <Form.Item
              name="marketingConsent"
              valuePropName="checked"
              label="Product updates and tips"
              extra="Receive occasional emails about new features, tips, and product updates."
            >
              <Switch
                disabled={!canEdit}
                onChange={(checked) => {
                  // When toggled on, default to user's email if field is empty
                  if (checked && !form.getFieldValue('marketingEmail') && user?.email) {
                    form.setFieldsValue({ marketingEmail: user.email });
                  }
                }}
              />
            </Form.Item>

            <Form.Item
              label="Marketing email"
              name="marketingEmail"
              extra={marketingConsent ? "This email will receive product news and tips." : "Enable marketing consent above to configure email."}
              rules={canEdit && marketingConsent ? [
                { required: true, message: 'Please enter an email address' },
                { type: 'email', message: 'Please enter a valid email address' },
              ] : []}
            >
              <Input
                placeholder="your@email.com"
                prefix={<MailOutlined />}
                size="large"
                disabled={!canEdit || !marketingConsent}
                style={{ maxWidth: 400 }}
              />
            </Form.Item>

            {canEdit && (
              <Form.Item>
                <Button type="primary" htmlType="submit" loading={saving}>
                  Save Preferences
                </Button>
              </Form.Item>
            )}
          </Form>
        </Card>

        {/* Danger Zone - Account Closure (owner only) */}
        {canCloseAccount && (
          <Card
            id="close-account"
            title={
              <Space>
                <WarningOutlined style={{ color: '#ff4d4f' }} />
                <span style={{ color: '#ff4d4f' }}>Danger Zone</span>
              </Space>
            }
            style={{ borderColor: '#ff4d4f' }}
          >
            {isPendingClosure ? (
              // Account is pending closure - show cancel option
              <div>
                <Alert
                  type="warning"
                  showIcon
                  icon={<ExclamationCircleOutlined />}
                  message="Account Closure Pending"
                  description={
                    <div>
                      <p>
                        Your account is scheduled for permanent deletion on{' '}
                        <strong>
                          {company?.closureEffectiveAt
                            ? new Date(company.closureEffectiveAt).toLocaleDateString('en-US', {
                                year: 'numeric',
                                month: 'long',
                                day: 'numeric',
                              })
                            : 'unknown date'}
                        </strong>.
                      </p>
                      <p>
                        You have <strong>{company?.daysUntilDeletion} day{company?.daysUntilDeletion !== 1 ? 's' : ''}</strong> to cancel this request.
                        Your API access will continue to work normally during this period.
                      </p>
                    </div>
                  }
                  style={{ marginBottom: 16 }}
                />
                <Button
                  type="primary"
                  size="large"
                  loading={cancellingClosure}
                  icon={<CheckCircleOutlined />}
                  onClick={() => {
                    modal.confirm({
                      title: 'Cancel Account Closure',
                      icon: <ExclamationCircleOutlined />,
                      content: 'Are you sure you want to cancel the account closure? Your account will be restored to active status.',
                      okText: 'Yes, Keep My Account',
                      cancelText: 'No',
                      onOk: handleCancelClosure,
                    });
                  }}
                >
                  Cancel Account Closure
                </Button>
              </div>
            ) : (
              // Account is active - show close option
              <div>
                <Paragraph type="secondary">
                  Once you close your account, all your data will be permanently deleted after a 30-day grace period.
                  This action cannot be undone.
                </Paragraph>
                <Link href="/ask/settings/close">
                  <Button danger size="large" icon={<DeleteOutlined />}>
                    Close Account...
                  </Button>
                </Link>
              </div>
            )}
          </Card>
        )}
      </Space>
    </div>
  );
}
