/**
 * Create API Key Modal
 *
 * Modal for creating a new API key with:
 * - Key name
 * - Description (optional)
 * - Environment selection (staging/production/all - filtered by user access)
 * - Expiration (optional, max 365 days)
 *
 * After creation, chains to success modal displaying API key ONCE.
 *
 * Access Control:
 * - Admins: Can create keys for any environment including "all"
 * - Developers: Can only create keys for their assigned environments
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Modal,
  Form,
  Input,
  Select,
  InputNumber,
  Space,
  Alert,
  Button,
  Typography,
  App,
} from 'antd';
import {
  KeyOutlined,
  CopyOutlined,
  ExclamationCircleOutlined,
  PlusOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { apiClient } from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text, Paragraph } = Typography;
const { TextArea } = Input;

interface CreateAPIKeyFormValues {
  name: string;
  description?: string;
  environment: string;
  expiresInDays?: number;
}

interface CreateAPIKeyResponse {
  keyId: string;
  key: string;
  name: string;
  environment: string;
  createdAt: string;
  expiresAt?: string;
  message: string;
}

interface CreateAPIKeyModalProps {
  open: boolean;
  onCancel: () => void;
  onSuccess: () => void;
}

export default function CreateAPIKeyModal({
  open,
  onCancel,
  onSuccess,
}: CreateAPIKeyModalProps): React.JSX.Element {
  const { message, modal } = App.useApp();
  const [form] = Form.useForm<CreateAPIKeyFormValues>();
  const { user, isAdmin } = useAuth();
  const { formatDate } = useTimezone();

  const [isLoading, setIsLoading] = useState(false);
  const [createdKey, setCreatedKey] = useState<CreateAPIKeyResponse | null>(null);
  const [keyCopied, setKeyCopied] = useState(false);

  // Reset form state when modal opens
  useEffect(() => {
    if (open) {
      form.resetFields();
      setCreatedKey(null);
      setKeyCopied(false);
    }
  }, [open, form]);

  // Get available environment options based on user role and access
  const getEnvironmentOptions = () => {
    const allOptions = [
      {
        label: 'Staging',
        value: 'staging',
        description: 'For pre-production testing',
      },
      {
        label: 'Production',
        value: 'production',
        description: 'For live production environment',
      },
      {
        label: 'All Environments',
        value: 'all',
        description: 'Access to all environments (admin only)',
      },
    ];

    // Admins can create keys for any environment
    if (isAdmin()) {
      return allOptions;
    }

    // Developers can only create keys for their assigned environments
    const userEnvs = user?.environmentAccess || [];
    return allOptions.filter(opt => {
      // "all" is admin-only
      if (opt.value === 'all') return false;
      return userEnvs.includes(opt.value);
    });
  };

  const environmentOptions = getEnvironmentOptions();

  const handleSubmit = async (values: CreateAPIKeyFormValues): Promise<void> => {
    setIsLoading(true);

    try {
      const response = await apiClient.post<CreateAPIKeyResponse>('/api-keys', {
        name: values.name,
        description: values.description,
        environment: values.environment,
        expiresInDays: values.expiresInDays,
      });

      setCreatedKey(response.data);
    } catch (err) {
      console.error('Failed to create API key:', err);
      const errorMessage = err instanceof Error ? err.message : 'Failed to create API key';
      message.error(errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  const handleCopyKey = () => {
    if (createdKey) {
      navigator.clipboard.writeText(createdKey.key);
      message.success('API key copied to clipboard!');
      setKeyCopied(true);
    }
  };

  const handleClose = () => {
    if (createdKey) {
      // Key was created - call onSuccess to refresh list
      onSuccess();
    } else {
      onCancel();
    }
    // Reset state
    form.resetFields();
    setCreatedKey(null);
    setKeyCopied(false);
  };

  const handleCancel = () => {
    if (createdKey && !keyCopied) {
      // Warn user they haven't copied the key
      modal.confirm({
        title: 'API Key Not Copied',
        icon: <ExclamationCircleOutlined />,
        content: 'You have not copied your API key. If you close this dialog, you will lose access to this key forever. Are you sure you want to close?',
        okText: 'Close Anyway',
        okType: 'danger',
        cancelText: 'Go Back',
        onOk: handleClose,
      });
    } else {
      handleClose();
    }
  };

  // Modal title and footer change based on whether key is created
  const modalTitle = createdKey ? (
    <Space>
      <KeyOutlined style={{ color: '#52c41a' }} />
      API Key Created Successfully
    </Space>
  ) : (
    <Space>
      <PlusOutlined />
      Create API Key
    </Space>
  );

  const modalFooter = createdKey ? (
    <Button
      type="primary"
      onClick={handleClose}
      disabled={!keyCopied}
    >
      {keyCopied ? 'Done' : 'Copy key first'}
    </Button>
  ) : (
    <Space>
      <Button onClick={handleCancel}>Cancel</Button>
      <Button
        type="primary"
        loading={isLoading}
        onClick={() => form.submit()}
        disabled={environmentOptions.length === 0}
      >
        Create API Key
      </Button>
    </Space>
  );

  return (
    <Modal
      open={open}
      title={modalTitle}
      onCancel={handleCancel}
      footer={modalFooter}
      width={600}
      closable={!createdKey}
      maskClosable={!createdKey}
    >
      {createdKey ? (
        // Success state - show created key
        <Space direction="vertical" size="large" style={{ width: '100%' }}>
          <Alert
            message="Important: Save Your API Key"
            description="This is the only time you'll see this key. Make sure to copy and store it securely before closing this dialog."
            type="error"
            showIcon
          />

          <div>
            <Text strong>API Key:</Text>
            <div
              style={{
                backgroundColor: '#f5f5f5',
                padding: '16px',
                borderRadius: '6px',
                marginTop: '8px',
                wordBreak: 'break-all',
                fontFamily: 'monospace',
              }}
            >
              <Text code style={{ fontSize: '14px' }}>
                {createdKey.key}
              </Text>
            </div>
            <Button
              type="primary"
              icon={<CopyOutlined />}
              onClick={handleCopyKey}
              style={{ marginTop: '8px' }}
              block
            >
              Copy to Clipboard
            </Button>
          </div>

          <div>
            <Paragraph>
              <strong>Name:</strong> {createdKey.name}
            </Paragraph>
            <Paragraph>
              <strong>Environment:</strong>{' '}
              <EnvironmentBadge environmentId={createdKey.environment as any} />
            </Paragraph>
            {createdKey.expiresAt && (
              <Paragraph>
                <strong>Expires:</strong> {formatDate(createdKey.expiresAt)}
              </Paragraph>
            )}
          </div>
        </Space>
      ) : (
        // Form state - create key
        <>
          <Alert
            message="Security Notice"
            description="The API key will only be displayed once. Make sure to copy and store it securely."
            type="warning"
            showIcon
            icon={<ExclamationCircleOutlined />}
            style={{ marginBottom: '24px' }}
          />

          <Form
            form={form}
            name="create-api-key"
            layout="vertical"
            onFinish={handleSubmit}
            autoComplete="off"
            requiredMark="optional"
          >
            {/* Key Name */}
            <Form.Item
              name="name"
              label="Key Name"
              rules={[
                { required: true, message: 'Key name is required' },
                { min: 1, max: 100, message: 'Key name must be 1-100 characters' },
              ]}
              tooltip="A descriptive name to help you identify this key"
            >
              <Input
                placeholder="e.g., Production API Key v1"
                size="large"
                prefix={<KeyOutlined />}
              />
            </Form.Item>

            {/* Description */}
            <Form.Item
              name="description"
              label="Description (Optional)"
              rules={[{ max: 500, message: 'Description must be at most 500 characters' }]}
              tooltip="Add additional context about how this key will be used"
            >
              <TextArea
                placeholder="e.g., Used for production web app integration"
                rows={2}
                maxLength={500}
                showCount
              />
            </Form.Item>

            {/* Environment */}
            <Form.Item
              name="environment"
              label="Environment"
              rules={[{ required: true, message: 'Environment is required' }]}
              tooltip="Select which environment(s) this key can access"
              extra={
                !isAdmin() && environmentOptions.length === 0
                  ? 'No environments assigned. Contact an admin.'
                  : undefined
              }
            >
              <Select
                placeholder="Select environment"
                size="large"
                options={environmentOptions}
                disabled={environmentOptions.length === 0}
              />
            </Form.Item>

            {/* Expiration */}
            <Form.Item
              name="expiresInDays"
              label="Expiration (Optional)"
              tooltip="Set an expiration date for this key (recommended for security)"
              rules={[
                { type: 'number', min: 1, max: 365, message: 'Expiration must be 1-365 days' },
              ]}
            >
              <InputNumber
                placeholder="e.g., 90"
                size="large"
                suffix="days"
                min={1}
                max={365}
                style={{ width: '100%' }}
              />
            </Form.Item>
          </Form>
        </>
      )}
    </Modal>
  );
}
