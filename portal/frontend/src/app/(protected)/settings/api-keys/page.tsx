/**
 * API Keys List Page
 *
 * Displays all API keys for the company with:
 * - List/table view
 * - Filter by environment
 * - Create new key button (all users, filtered by environment access)
 * - Revoke key action (own keys or admin)
 * - Rotate key action (atomic: create new + revoke old)
 * - Copy key prefix
 * - Last used timestamp
 *
 * Access Control:
 * - Admins: See all keys, can revoke/rotate any key
 * - Developers: See keys for assigned environments, can revoke/rotate own keys
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import {
  Card,
  Button,
  Table,
  Space,
  Tag,
  Typography,
  Popconfirm,
  message,
  Select,
  Tooltip,
  Empty,
  Modal,
  Alert,
} from 'antd';
import {
  PlusOutlined,
  DeleteOutlined,
  CopyOutlined,
  KeyOutlined,
  ExclamationCircleOutlined,
  SyncOutlined,
  EyeOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import { apiClient } from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import CreateAPIKeyModal from '@/components/api-keys/CreateAPIKeyModal';

const { Title, Text } = Typography;

interface APIKey {
  keyId: string;
  name: string;
  description?: string;
  environment: string;
  keyPrefix: string;
  createdAt: string;
  createdBy: string;
  lastUsedAt?: string;
  expiresAt?: string;
  active: boolean;
}

export default function APIKeysPage(): React.JSX.Element | null {
  const router = useRouter();
  const { user, isAuthenticated, isLoading: authLoading, isAdmin } = useAuth();
  const { formatDateTime, formatDate } = useTimezone();

  const [apiKeys, setApiKeys] = useState<APIKey[]>([]);
  const [hasAnyKeys, setHasAnyKeys] = useState(false);  // Track if company has any keys at all
  const [isLoading, setIsLoading] = useState(true);
  const [selectedEnvironment, setSelectedEnvironment] = useState<string | undefined>(undefined);
  const [selectedStatus, setSelectedStatus] = useState<string>('active');  // Default to active
  const [rotatingKey, setRotatingKey] = useState<APIKey | null>(null);
  const [rotateLoading, setRotateLoading] = useState(false);
  const [newRotatedKey, setNewRotatedKey] = useState<string | null>(null);
  const [rotatedKeyCopied, setRotatedKeyCopied] = useState(false);
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);

  // Redirect to signin if not authenticated
  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch API keys function
  const fetchAPIKeys = async () => {
    if (!user) return;

    setIsLoading(true);
    try {
      const params = new URLSearchParams();
      if (selectedEnvironment) {
        params.append('environment', selectedEnvironment);
      }
      // active_only: true for 'active', false for 'all' or 'revoked'
      if (selectedStatus === 'active') {
        params.append('active_only', 'true');
      } else {
        params.append('active_only', 'false');
      }

      const response = await apiClient.get<{ apiKeys: APIKey[]; total: number }>(
        `/api-keys?${params.toString()}`
      );

      // Client-side filter for 'revoked' status (API returns all when active_only=false)
      let keys = response.data.apiKeys;
      if (selectedStatus === 'revoked') {
        keys = keys.filter(k => !k.active);
      }

      setApiKeys(keys);

      // Track if company has any keys (for empty state messaging)
      // Only update on unfiltered fetch
      if (!selectedEnvironment && selectedStatus === 'active') {
        setHasAnyKeys(response.data.total > 0 || keys.length > 0);
      } else if (keys.length > 0) {
        setHasAnyKeys(true);
      }
    } catch (err) {
      console.error('Failed to fetch API keys:', err);
      const errorMessage = err instanceof Error ? err.message : 'Failed to load API keys';
      message.error(errorMessage);
    } finally {
      setIsLoading(false);
    }
  };

  // Fetch on mount and when filters change
  useEffect(() => {
    fetchAPIKeys();
  }, [user, selectedEnvironment, selectedStatus]);

  const handleRevokeKey = async (keyId: string, keyName: string) => {
    try {
      await apiClient.delete(`/api-keys/${keyId}`);

      message.success(`API key "${keyName}" revoked successfully`);

      // Update key status in list (don't remove - keep for audit visibility)
      setApiKeys(prev =>
        prev.map(key =>
          key.keyId === keyId ? { ...key, active: false } : key
        )
      );
    } catch (err: unknown) {
      console.error('Failed to revoke API key:', err);
      // Extract error message from axios error response
      let errorMessage = 'Failed to revoke API key';
      if (err && typeof err === 'object' && 'response' in err) {
        const axiosErr = err as { response?: { data?: { detail?: string } } };
        errorMessage = axiosErr.response?.data?.detail || errorMessage;
      } else if (err instanceof Error) {
        errorMessage = err.message;
      }
      message.error(errorMessage);
    }
  };

  const handleCopyPrefix = (keyPrefix: string) => {
    navigator.clipboard.writeText(keyPrefix);
    message.success('Key prefix copied to clipboard');
  };

  const handleRotateKey = async () => {
    if (!rotatingKey) return;

    setRotateLoading(true);
    try {
      const response = await apiClient.post<{ key: string; keyId: string }>(
        `/api-keys/${rotatingKey.keyId}/rotate`
      );

      setNewRotatedKey(response.data.key);

      // Refresh the list after rotation
      const params = new URLSearchParams();
      if (selectedEnvironment) {
        params.append('environment', selectedEnvironment);
      }
      const listResponse = await apiClient.get<{ apiKeys: APIKey[]; total: number }>(
        `/api-keys?${params.toString()}`
      );
      setApiKeys(listResponse.data.apiKeys);
    } catch (err) {
      console.error('Failed to rotate API key:', err);
      const errorMessage = err instanceof Error ? err.message : 'Failed to rotate API key';
      message.error(errorMessage);
      setRotatingKey(null);
    } finally {
      setRotateLoading(false);
    }
  };

  const handleCopyNewKey = () => {
    if (newRotatedKey) {
      navigator.clipboard.writeText(newRotatedKey);
      message.success('New API key copied to clipboard!');
      setRotatedKeyCopied(true);
    }
  };

  const handleCloseRotateModal = () => {
    setRotatingKey(null);
    setNewRotatedKey(null);
    setRotatedKeyCopied(false);
  };

  // Check if user can manage a key (admin or key creator)
  const canManageKey = (key: APIKey): boolean => {
    if (isAdmin()) return true;
    // User can manage keys they created
    return key.createdBy === user?.userId || key.createdBy === user?.email;
  };

  const getEnvironmentColor = (environment: string): string => {
    switch (environment) {
      case 'production':
        return 'red';
      case 'staging':
        return 'orange';
      case 'dev':
        return 'blue';
      case 'all':
        return 'purple';
      default:
        return 'default';
    }
  };

  const columns: ColumnsType<APIKey> = [
    {
      title: 'Name',
      dataIndex: 'name',
      key: 'name',
      render: (name: string, record: APIKey) => (
        <Space direction="vertical" size={0}>
          <Text strong>{name}</Text>
          {record.description && (
            <Text type="secondary" style={{ fontSize: '12px' }}>
              {record.description}
            </Text>
          )}
        </Space>
      ),
    },
    {
      title: 'Environment',
      dataIndex: 'environment',
      key: 'environment',
      render: (environment: string) => (
        <EnvironmentBadge environmentId={environment as any} />
      ),
    },
    {
      title: 'Key Prefix',
      dataIndex: 'keyPrefix',
      key: 'keyPrefix',
      render: (keyPrefix: string) => (
        <Space>
          <Text code>{keyPrefix}...</Text>
          <Tooltip title="Copy prefix">
            <Button
              type="text"
              size="small"
              icon={<CopyOutlined />}
              onClick={() => handleCopyPrefix(keyPrefix)}
            />
          </Tooltip>
        </Space>
      ),
    },
    {
      title: 'Last Used',
      dataIndex: 'lastUsedAt',
      key: 'lastUsedAt',
      render: (lastUsedAt?: string) => (
        <Text type="secondary">{lastUsedAt ? formatDateTime(lastUsedAt) : 'Never'}</Text>
      ),
    },
    {
      title: 'Created',
      dataIndex: 'createdAt',
      key: 'createdAt',
      render: (createdAt: string) => (
        <Text type="secondary">{formatDate(createdAt)}</Text>
      ),
    },
    {
      title: 'Status',
      dataIndex: 'active',
      key: 'active',
      render: (active: boolean) => (
        <Tag color={active ? 'green' : 'default'}>{active ? 'Active' : 'Revoked'}</Tag>
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      render: (_value: unknown, record: APIKey) => (
        <Space>
          {record.active && canManageKey(record) && (
            <>
              <Tooltip title="Create new key with same settings and revoke this one">
                <Button
                  type="text"
                  icon={<SyncOutlined />}
                  onClick={() => setRotatingKey(record)}
                >
                  Rotate
                </Button>
              </Tooltip>
              <Popconfirm
                title="Revoke API Key"
                description={
                  <>
                    Are you sure you want to revoke &quot;{record.name}&quot;?
                    <br />
                    This action cannot be undone.
                  </>
                }
                onConfirm={() => handleRevokeKey(record.keyId, record.name)}
                okText="Revoke"
                okType="danger"
                cancelText="Cancel"
                icon={<ExclamationCircleOutlined style={{ color: 'red' }} />}
              >
                <Button danger type="text" icon={<DeleteOutlined />}>
                  Revoke
                </Button>
              </Popconfirm>
            </>
          )}
          {!canManageKey(record) && record.active && (
            <Tooltip title="You can only view keys created by others">
              <Tag icon={<EyeOutlined />} color="default">View only</Tag>
            </Tooltip>
          )}
        </Space>
      ),
    },
  ];

  if (authLoading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Text>Loading...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <>
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <KeyOutlined style={{ marginRight: 8 }} />
            API Keys
          </Title>
          <Text type="secondary">Manage your API keys for different environments</Text>
        </div>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            size="large"
            onClick={() => setIsCreateModalOpen(true)}
          >
            Create API Key
          </Button>
        </div>

        {/* Filters */}
        <Card>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Space size="large">
              <Space>
                <Text>Environment:</Text>
                <Select
                  style={{ width: 180 }}
                  placeholder="All environments"
                  allowClear
                  value={selectedEnvironment}
                  onChange={value => setSelectedEnvironment(value)}
                  options={[
                    { label: 'Staging', value: 'staging' },
                    { label: 'Production', value: 'production' },
                    { label: 'All Environments', value: 'all' },
                  ]}
                />
              </Space>
              <Space>
                <Text>Status:</Text>
                <Select
                  style={{ width: 140 }}
                  value={selectedStatus}
                  onChange={value => setSelectedStatus(value)}
                  options={[
                    { label: 'Active', value: 'active' },
                    { label: 'Revoked', value: 'revoked' },
                    { label: 'All', value: 'all' },
                  ]}
                />
              </Space>
            </Space>
            <Tooltip title="Refresh">
              <Button
                icon={<ReloadOutlined />}
                onClick={fetchAPIKeys}
                loading={isLoading}
              />
            </Tooltip>
          </div>
        </Card>

        {/* API Keys Table */}
        <Card>
          <Table
            columns={columns}
            dataSource={apiKeys}
            loading={isLoading}
            rowKey="keyId"
            pagination={{
              defaultPageSize: 10,
              showSizeChanger: true,
              pageSizeOptions: ['10', '25', '50', '100'],
              showTotal: total => `Total ${total} API keys`,
            }}
            locale={{
              emptyText: (
                <Empty
                  image={<KeyOutlined style={{ fontSize: 64, color: '#d9d9d9' }} />}
                  description={
                    hasAnyKeys ? (
                      // Filtered results are empty
                      <Text>No API keys match the selected filters</Text>
                    ) : (
                      // No keys at all
                      <Space direction="vertical">
                        <Text>No API keys found</Text>
                        <Button
                          type="primary"
                          icon={<PlusOutlined />}
                          onClick={() => setIsCreateModalOpen(true)}
                        >
                          Create Your First API Key
                        </Button>
                      </Space>
                    )
                  }
                />
              ),
            }}
          />
        </Card>
      </Space>

      {/* Rotate Key Modal */}
      <Modal
        open={!!rotatingKey}
        title={newRotatedKey ? 'Key Rotated Successfully' : 'Rotate API Key'}
        onCancel={handleCloseRotateModal}
        footer={
          newRotatedKey
            ? [
                <Button
                  key="done"
                  type="primary"
                  onClick={handleCloseRotateModal}
                  disabled={!rotatedKeyCopied}
                >
                  {rotatedKeyCopied ? 'Done' : 'Copy key first'}
                </Button>,
              ]
            : [
                <Button key="cancel" onClick={handleCloseRotateModal}>
                  Cancel
                </Button>,
                <Button
                  key="rotate"
                  type="primary"
                  loading={rotateLoading}
                  onClick={handleRotateKey}
                >
                  Rotate Key
                </Button>,
              ]
        }
        width={600}
        closable={!newRotatedKey}
        maskClosable={!newRotatedKey}
      >
        {!newRotatedKey ? (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Alert
              message="What is Key Rotation?"
              description="Rotation creates a new API key with the same settings (name, environment) and immediately revokes the old key. Use this to refresh credentials without losing your key configuration."
              type="info"
              showIcon
            />
            {rotatingKey && (
              <div>
                <Text>You are about to rotate:</Text>
                <div
                  style={{
                    backgroundColor: '#f5f5f5',
                    padding: '12px',
                    borderRadius: '6px',
                    marginTop: '8px',
                  }}
                >
                  <Text strong>{rotatingKey.name}</Text>
                  <br />
                  <Text type="secondary">
                    <EnvironmentBadge environmentId={rotatingKey.environment as any} /> • Prefix:{' '}
                    {rotatingKey.keyPrefix}...
                  </Text>
                </div>
              </div>
            )}
            <Alert
              message="Important"
              description="The old key will stop working immediately. Make sure you're ready to update your application with the new key."
              type="warning"
              showIcon
            />
          </Space>
        ) : (
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            <Alert
              message="Save Your New API Key"
              description="This is the only time you'll see this key. Copy and store it securely before closing."
              type="error"
              showIcon
            />
            <div>
              <Text strong>New API Key:</Text>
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
                  {newRotatedKey}
                </Text>
              </div>
              <Button
                type="primary"
                icon={<CopyOutlined />}
                onClick={handleCopyNewKey}
                style={{ marginTop: '8px' }}
                block
              >
                Copy to Clipboard
              </Button>
            </div>
            <Text type="success">
              ✓ The old key has been revoked and is no longer valid.
            </Text>
            <Alert
              type="info"
              showIcon
              message="Restart your coding agent"
              description="If you have an MCP server configured with this key, restart your coding agent to use the new one."
            />
          </Space>
        )}
      </Modal>

      {/* Create API Key Modal */}
      <CreateAPIKeyModal
        open={isCreateModalOpen}
        onCancel={() => setIsCreateModalOpen(false)}
        onSuccess={() => {
          setIsCreateModalOpen(false);
          fetchAPIKeys();
        }}
      />
    </>
  );
}
