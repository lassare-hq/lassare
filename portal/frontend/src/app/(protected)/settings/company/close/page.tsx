'use client';

/**
 * Account Closure Page
 *
 * Allows company admins to initiate account closure.
 * Requires:
 * - Password verification
 * - Company name confirmation
 *
 * Uses:
 * - GET /v1/companies/me/closure-requirements - Check if closure is allowed
 * - POST /v1/companies/me/close - Initiate closure
 */

import React, { useEffect, useState } from 'react';
import {
  App,
  Card,
  Form,
  Input,
  Button,
  Space,
  Typography,
  Alert,
  Spin,
  Modal,
  Steps,
  Checkbox,
  Divider,
  List,
} from 'antd';
import {
  ExclamationCircleOutlined,
  WarningOutlined,
  DeleteOutlined,
  ArrowLeftOutlined,
  LockOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { notifyClosureStatusChanged } from '@/components/PendingClosureBanner';
import api from '@/services/api-client';
import { useAuth } from '@/contexts/AuthContext';

const { Title, Text, Paragraph } = Typography;

interface ClosureRequirements {
  canClose: boolean;
  error: string | null;
  companyName: string;
  userCount: number;
}

interface ClosureResponse {
  message: string;
  status: string;
  closureRequestedAt: string;
  closureEffectiveAt: string;
  daysUntilDeletion: number;
}

export default function CloseAccountPage() {
  const { message, modal } = App.useApp();
  const router = useRouter();
  const [form] = Form.useForm();
  const { isAdmin } = useAuth();

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [requirements, setRequirements] = useState<ClosureRequirements | null>(null);
  const [currentStep, setCurrentStep] = useState(0);
  const [confirmations, setConfirmations] = useState({
    dataLoss: false,
    understand30Days: false,
  });

  // Check if all confirmations are checked
  const allConfirmed = Object.values(confirmations).every(Boolean);

  useEffect(() => {
    if (!isAdmin()) {
      message.error('Only company admins can close accounts');
      router.push('/settings/company');
      return;
    }
    fetchRequirements();
  }, []);

  const fetchRequirements = async () => {
    setLoading(true);
    try {
      const response = await api.get<ClosureRequirements>('/companies/me/closure-requirements');
      setRequirements(response.data);

      if (!response.data.canClose) {
        message.error(response.data.error || 'Account cannot be closed at this time');
      }
    } catch (error: any) {
      console.error('Failed to fetch closure requirements:', error);
      const errorMessage = error.response?.data?.message || 'Failed to load closure requirements';
      message.error(errorMessage);

      // Redirect if forbidden
      if (error.response?.status === 403) {
        router.push('/settings/company');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (values: { password: string; companyNameConfirmation: string }) => {
    // Final confirmation modal
    modal.confirm({
      title: 'Confirm Account Closure',
      icon: <ExclamationCircleOutlined style={{ color: '#ff4d4f' }} />,
      content: (
        <div>
          <Paragraph>
            You are about to initiate account closure for <Text strong>{requirements?.companyName}</Text>.
          </Paragraph>
          <Paragraph type="danger">
            This action will permanently delete all data after 30 days. This cannot be undone.
          </Paragraph>
          <Paragraph>
            Are you absolutely sure you want to proceed?
          </Paragraph>
        </div>
      ),
      okText: 'Yes, Close My Account',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        await initiateClose(values);
      },
    });
  };

  const initiateClose = async (values: { password: string; companyNameConfirmation: string }) => {
    setSubmitting(true);
    try {
      const response = await api.post<ClosureResponse>('/companies/me/close', {
        password: values.password,
        companyNameConfirmation: values.companyNameConfirmation,
      });

      message.success('Account closure initiated successfully');
      // Notify layout banner to show pending closure
      notifyClosureStatusChanged();

      // Show success modal with next steps
      modal.success({
        title: 'Account Closure Initiated',
        content: (
          <div>
            <Paragraph>
              Your account closure has been initiated. Your account and all data will be permanently deleted on:
            </Paragraph>
            <Paragraph strong style={{ fontSize: '18px', color: '#ff4d4f' }}>
              {new Date(response.data.closureEffectiveAt).toLocaleDateString('en-US', {
                year: 'numeric',
                month: 'long',
                day: 'numeric',
              })}
            </Paragraph>
            <Paragraph>
              You have {response.data.daysUntilDeletion} days to cancel this request.
              Your API access will continue to work normally during this period.
            </Paragraph>
            <Paragraph type="secondary">
              All company admins have been notified via email.
            </Paragraph>
          </div>
        ),
        okText: 'Go to Company Settings',
        onOk: () => {
          router.push('/settings/company');
        },
      });
    } catch (error: any) {
      console.error('Failed to close account:', error);
      const errorData = error.response?.data;

      if (errorData?.error === 'validation_error') {
        // Handle specific validation errors
        const errorMessage = errorData.message || 'Validation failed';
        if (errorMessage.includes('password') || errorMessage.includes('Password')) {
          form.setFields([{ name: 'password', errors: ['Incorrect password'] }]);
        } else if (errorMessage.includes('Company name')) {
          form.setFields([{ name: 'companyNameConfirmation', errors: [errorMessage] }]);
        } else {
          message.error(errorMessage);
        }
      } else {
        message.error(errorData?.message || 'Failed to close account. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const renderStep0 = () => (
    <div>
      <Title level={4}>
        <WarningOutlined style={{ color: '#faad14', marginRight: 8 }} />
        Important Information
      </Title>

      <Alert
        type="error"
        showIcon
        icon={<ExclamationCircleOutlined />}
        message="Permanent Data Deletion"
        description="Closing your account will permanently delete all your data after a 30-day grace period. This action cannot be undone."
        style={{ marginBottom: 24 }}
      />

      <Card title="What will be deleted" style={{ marginBottom: 24 }}>
        <List
          size="small"
          dataSource={[
            'All projects and their configurations',
            'All API keys (immediate revocation after grace period)',
            'All approvers and notification settings',
            'All webhooks and integrations',
            'All team members and their access',
            'All audit logs and usage history',
            `${requirements?.userCount || 0} user account(s)`,
          ]}
          renderItem={(item) => (
            <List.Item>
              <Text type="danger">
                <DeleteOutlined style={{ marginRight: 8 }} />
                {item}
              </Text>
            </List.Item>
          )}
        />
      </Card>

      <Divider>Confirm Understanding</Divider>

      <Space direction="vertical" style={{ width: '100%' }}>
        <Checkbox
          checked={confirmations.dataLoss}
          onChange={(e) => setConfirmations({ ...confirmations, dataLoss: e.target.checked })}
        >
          I understand that all my data will be permanently deleted and cannot be recovered.
        </Checkbox>

        <Checkbox
          checked={confirmations.understand30Days}
          onChange={(e) => setConfirmations({ ...confirmations, understand30Days: e.target.checked })}
        >
          I understand that I have 30 days to cancel this request before permanent deletion.
        </Checkbox>
      </Space>

      <div style={{ marginTop: 32, textAlign: 'right' }}>
        <Space>
          <Link href="/settings/company">
            <Button icon={<ArrowLeftOutlined />}>Cancel</Button>
          </Link>
          <Button
            type="primary"
            danger
            disabled={!allConfirmed}
            onClick={() => setCurrentStep(1)}
          >
            Continue
          </Button>
        </Space>
      </div>
    </div>
  );

  const renderStep1 = () => (
    <div>
      <Title level={4}>
        <LockOutlined style={{ marginRight: 8 }} />
        Security Verification
      </Title>

      <Alert
        type="info"
        showIcon
        message="Verify Your Identity"
        description="To protect your account, please enter your password and confirm your company name."
        style={{ marginBottom: 24 }}
      />

      <Form
        form={form}
        layout="vertical"
        onFinish={handleSubmit}
        disabled={submitting}
      >
        <Form.Item
          label="Your Password"
          name="password"
          rules={[
            { required: true, message: 'Please enter your password' },
          ]}
        >
          <Input.Password
            placeholder="Enter your password"
            size="large"
            prefix={<LockOutlined />}
          />
        </Form.Item>

        <Form.Item
          label={
            <span>
              Type <Text strong code>{requirements?.companyName}</Text> to confirm
            </span>
          }
          name="companyNameConfirmation"
          rules={[
            { required: true, message: 'Please type your company name to confirm' },
            {
              validator: (_, value) =>
                value === requirements?.companyName
                  ? Promise.resolve()
                  : Promise.reject(new Error(`Company name must match exactly: ${requirements?.companyName}`)),
            },
          ]}
        >
          <Input
            placeholder={`Type "${requirements?.companyName}" exactly as shown`}
            size="large"
            prefix={<TeamOutlined />}
          />
        </Form.Item>

        <div style={{ marginTop: 32, textAlign: 'right' }}>
          <Space>
            <Button
              icon={<ArrowLeftOutlined />}
              onClick={() => setCurrentStep(0)}
              disabled={submitting}
            >
              Back
            </Button>
            <Button
              type="primary"
              danger
              htmlType="submit"
              loading={submitting}
              icon={<DeleteOutlined />}
            >
              Close Account
            </Button>
          </Space>
        </div>
      </Form>
    </div>
  );

  if (loading) {
    return (
      <Card>
        <div style={{ textAlign: 'center', padding: '40px' }}>
          <Spin size="large" />
          <Paragraph style={{ marginTop: 16 }}>Loading...</Paragraph>
        </div>
      </Card>
    );
  }

  if (!requirements?.canClose) {
    return (
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        <div>
          <Title level={2}>
            <DeleteOutlined style={{ color: '#ff4d4f' }} /> Close Account
          </Title>
        </div>

        <Card>
          <Alert
            type="error"
            showIcon
            message="Account Cannot Be Closed"
            description={requirements?.error || 'Your account cannot be closed at this time.'}
            style={{ marginBottom: 24 }}
          />

          <Link href="/settings/company">
            <Button icon={<ArrowLeftOutlined />}>Back to Company Settings</Button>
          </Link>
        </Card>
      </Space>
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <div>
        <Title level={2}>
          <DeleteOutlined style={{ color: '#ff4d4f' }} /> Close Account
        </Title>
        <Text type="secondary">
          Permanently close your Lassare account and delete all associated data
        </Text>
      </div>

      <Card>
        <Steps
          current={currentStep}
          items={[
            {
              title: 'Review',
              description: 'Understand the consequences',
              icon: <WarningOutlined />,
            },
            {
              title: 'Verify',
              description: 'Confirm your identity',
              icon: <LockOutlined />,
            },
          ]}
          style={{ marginBottom: 32 }}
        />

        {currentStep === 0 && renderStep0()}
        {currentStep === 1 && renderStep1()}
      </Card>
    </Space>
  );
}
