/**
 * Webhooks Settings Page
 *
 * Company-level webhook management.
 *
 * Features:
 * - List all company webhooks with displayName and status
 * - Add new webhook (company-level, not project-scoped)
 * - Quick actions (view details, test, disable/enable)
 * - Filter by status
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Card, Button, Table, Space, Tag, Typography, Tooltip, Select, Input, App, Empty, Row, Col, Statistic } from 'antd';
import {
  EyeOutlined,
  ThunderboltOutlined,
  StopOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ApiOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  WarningOutlined,
  SwapOutlined,
  LockOutlined,
  SafetyOutlined,
  EditOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import { useTimezone } from '@/hooks/useTimezone';
import api from '@/services/api-client';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import { EnvironmentId } from '@/types/approver';

const { Title, Text } = Typography;
const { Option } = Select;

interface Webhook {
  webhookId: string;
  companyId: string;
  displayName: string;
  description?: string;
  url: string;
  events: string[];
  enabled: boolean;
  circuitBreakerOpen: boolean;
  failureCount: number;
  lastSuccessAt?: string;
  lastFailureAt?: string;
  totalDeliveries: number;
  successfulDeliveries: number;
  failedDeliveries: number;
  createdAt: string;
  updatedAt: string;
  // Phase 42b - Auth configuration
  authMode?: 'shared_secret' | 'separate_credentials';
  callbackUrl?: string;
  requireTimestamp?: boolean;
  // Environment scope
  environmentId?: EnvironmentId;
  webhookType?: 'system_approver' | 'notification';
}

// Derive display status from enabled and circuitBreakerOpen
const getWebhookStatus = (webhook: Webhook): 'active' | 'inactive' | 'error' => {
  if (webhook.circuitBreakerOpen) return 'error';
  return webhook.enabled ? 'active' : 'inactive';
};

/**
 * Format large numbers compactly (e.g., 1234 -> "1.2k", 1500000 -> "1.5m")
 */
const formatCompactNumber = (num: number): string => {
  if (num >= 1_000_000) {
    return `${(num / 1_000_000).toFixed(1).replace(/\.0$/, '')}m`;
  }
  if (num >= 1_000) {
    return `${(num / 1_000).toFixed(1).replace(/\.0$/, '')}k`;
  }
  return num.toString();
};

export default function WebhooksPage(): React.JSX.Element | null {
  const router = useRouter();
  const { message, modal } = App.useApp();
  const { user, isAuthenticated, isLoading } = useAuth();
  const { formatDateTime } = useTimezone();

  const [webhooks, setWebhooks] = useState<Webhook[]>([]);
  const [loading, setLoading] = useState(false);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [environmentFilter, setEnvironmentFilter] = useState<string>('all');
  const [searchText, setSearchText] = useState<string>('');

  const [testingWebhook, setTestingWebhook] = useState<string | null>(null);
  const [resettingCircuitBreaker, setResettingCircuitBreaker] = useState<string | null>(null);

  // Access control: admin can modify any webhook, non-admin only staging
  const isAdmin = user?.role === 'admin';
  const canModifyWebhook = (webhook: Webhook) => {
    if (isAdmin) return true;
    return webhook.environmentId === 'staging';
  };

  // Navigate to webhook page
  const handleWebhookClick = (webhook: Webhook) => {
    router.push(`/settings/webhooks/${webhook.webhookId}`);
  };

  useEffect(() => {
    if (isAuthenticated && user) {
      fetchWebhooks();
    }
  }, [isAuthenticated, user]);

  const fetchWebhooks = async (showLoading = true) => {
    if (showLoading) setLoading(true);
    try {
      // Use api client instead of raw fetch
      const response = await api.get('/webhooks');
      // Sort webhooks alphabetically by displayName
      const sortedWebhooks = (response.data.webhooks || []).sort(
        (a: Webhook, b: Webhook) => a.displayName.localeCompare(b.displayName)
      );
      setWebhooks(sortedWebhooks);
    } catch (error: any) {
      console.error('Failed to fetch webhooks:', error);
      if (error.response?.status === 401) {
        router.push('/auth/signin');
      } else {
        setWebhooks([]);
      }
    } finally {
      if (showLoading) setLoading(false);
    }
  };

  const handleToggleStatus = async (webhookId: string, currentEnabled: boolean) => {
    try {
      const newEnabled = !currentEnabled;
      await api.put(`/webhooks/${webhookId}`, { enabled: newEnabled });
      message.success(`Webhook ${newEnabled ? 'enabled' : 'disabled'}`);
      fetchWebhooks();
    } catch (error: any) {
      console.error('Failed to toggle webhook:', error);
      message.error(error.message || 'Failed to update webhook status');
    }
  };

  const handleTestWebhook = async (webhookId: string) => {
    setTestingWebhook(webhookId);
    try {
      const response = await api.post(`/webhooks/${webhookId}/test`);
      const result = response.data;
      if (result.success) {
        message.success(`Test successful (HTTP ${result.statusCode}) - ${result.deliveryTimeMs}ms`);
      } else {
        message.error(result.message || 'Test failed');
      }
      fetchWebhooks(false); // Refresh stats without showing loading spinner
    } catch (error: any) {
      console.error('Failed to test webhook:', error);

      // Check if the webhook has circuit breaker open after failed test
      const webhook = webhooks.find(w => w.webhookId === webhookId);
      if (webhook?.circuitBreakerOpen) {
        message.error('Circuit breaker is open due to consecutive failures. Reset the circuit breaker to resume testing.');
      } else {
        // Generic error message for other failures
        message.error('Test failed. Please check your webhook configuration.');
      }

      fetchWebhooks(false); // Refresh to get updated circuit breaker status
    } finally {
      setTestingWebhook(null);
    }
  };

  const handleResetCircuitBreaker = async (webhookId: string) => {
    setResettingCircuitBreaker(webhookId);
    try {
      await api.post(`/webhooks/${webhookId}/reset-circuit-breaker`);
      message.success('Circuit breaker reset successfully');
      fetchWebhooks(false);
    } catch (error: any) {
      console.error('Failed to reset circuit breaker:', error);
      message.error(error.message || 'Failed to reset circuit breaker');
    } finally {
      setResettingCircuitBreaker(null);
    }
  };

  const handleDeleteWebhook = async (webhookId: string, webhookName: string) => {
    modal.confirm({
      title: 'Delete Webhook',
      content: `Are you sure you want to delete "${webhookName}"? This action cannot be undone.`,
      okText: 'Delete',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        try {
          await api.delete(`/webhooks/${webhookId}`);
          message.success('Webhook deleted successfully');
          fetchWebhooks(false);
        } catch (error: any) {
          console.error('Failed to delete webhook:', error);
          message.error(error.response?.data?.message || error.message || 'Failed to delete webhook');
        }
      },
    });
  };

  // Updated columns for company-level webhooks with displayName
  const columns: ColumnsType<Webhook> = [
    {
      title: 'Webhook',
      key: 'webhook',
      width: 280,
      render: (_, record: Webhook) => (
        <Space
          style={{ cursor: 'pointer' }}
          onClick={() => handleWebhookClick(record)}
        >
          <ApiOutlined style={{ fontSize: '18px', color: '#722ed1' }} />
          <Space direction="vertical" size={0}>
            <Space size={4}>
              <Text strong>{record.displayName}</Text>
              {/* Show webhook type badge */}
              {record.webhookType === 'system_approver' && (
                <Tag color="purple" style={{ fontSize: '10px', margin: 0 }}>
                  System Approver
                </Tag>
              )}
              {record.webhookType === 'notification' && (
                <Tag color="blue" style={{ fontSize: '10px', margin: 0 }}>
                  Notification
                </Tag>
              )}
            </Space>
            {record.description && (
              <Text type="secondary" style={{ fontSize: '12px' }}>
                {record.description.length > 50
                  ? `${record.description.substring(0, 50)}...`
                  : record.description}
              </Text>
            )}
            <Text
              type="secondary"
              style={{ fontSize: '11px' }}
              copyable={{ text: record.webhookId, tooltips: ['Copy ID', 'Copied!'] }}
            >
              {record.webhookId}
            </Text>
          </Space>
        </Space>
      ),
    },
    {
      title: 'URL',
      dataIndex: 'url',
      key: 'url',
      width: 240,
      ellipsis: true,
      render: (url: string, record: Webhook) => {
        // Remove protocol for display to save space
        const displayUrl = url.replace(/^https?:\/\//, '');
        return (
          <Space direction="vertical" size={0}>
            <Tooltip title={url}>
              <Text code style={{ fontSize: '11px' }}>
                {displayUrl.length > 35 ? `${displayUrl.substring(0, 35)}...` : displayUrl}
              </Text>
            </Tooltip>
          {/* Auth mode indicator */}
          <Space size={4} wrap style={{ marginTop: 4 }}>
            {/* Only show events for non-system_approver webhooks, and don't show ['all'] */}
            {record.webhookType !== 'system_approver' &&
             record.events &&
             record.events.length > 0 &&
             !(record.events.length === 1 && record.events[0] === 'all') && (
              <>
                {record.events.slice(0, 3).map(event => (
                  <Tag key={event} style={{ fontSize: '10px', margin: 0 }}>
                    {event}
                  </Tag>
                ))}
                {record.events.length > 3 && (
                  <Tag style={{ fontSize: '10px', margin: 0 }}>+{record.events.length - 3}</Tag>
                )}
              </>
            )}
            {/* Show auth mode indicator */}
            {record.authMode === 'shared_secret' && (
              <Tooltip title="Shared secret authentication (bidirectional)">
                <Tag icon={<LockOutlined />} color="blue" style={{ fontSize: '10px', margin: 0 }}>
                  Shared
                </Tag>
              </Tooltip>
            )}
            {record.authMode === 'separate_credentials' && (
              <Tooltip title="Separate credentials (outbound + callback secret)">
                <Tag icon={<SafetyOutlined />} color="purple" style={{ fontSize: '10px', margin: 0 }}>
                  Enterprise
                </Tag>
              </Tooltip>
            )}
            {/* Show callback enabled indicator */}
            {record.callbackUrl && (
              <Tooltip title="Bidirectional webhook (can receive decisions)">
                <Tag icon={<SwapOutlined />} color="green" style={{ fontSize: '10px', margin: 0 }}>
                  Callback
                </Tag>
              </Tooltip>
            )}
          </Space>
          </Space>
        );
      },
    },
    {
      title: 'Status',
      key: 'status',
      width: 120,
      render: (_: unknown, record: Webhook) => {
        const status = getWebhookStatus(record);
        const config: Record<string, { color: string; icon: React.ReactNode }> = {
          active: { color: 'green', icon: <CheckCircleOutlined /> },
          inactive: { color: 'red', icon: <StopOutlined /> },
          error: { color: 'red', icon: <StopOutlined /> },
        };
        return (
          <Tag color={config[status]?.color || 'default'} icon={config[status]?.icon}>
            {status.toUpperCase()}
          </Tag>
        );
      },
    },
    {
      title: 'Deliveries',
      key: 'deliveries',
      width: 150,
      render: (_: unknown, record: Webhook) => {
        const total = record.totalDeliveries || 0;
        const successful = record.successfulDeliveries || 0;
        const failed = record.failedDeliveries || 0;
        if (total === 0) {
          return <Text type="secondary">No deliveries</Text>;
        }
        const rate = (successful / total) * 100;
        return (
          <Space direction="vertical" size={0}>
            <Space size={8}>
              <Tooltip title={`${successful} successful / ${total} total`}>
                <Text strong>{formatCompactNumber(total)}</Text>
              </Tooltip>
              <Tooltip title={`${successful} successful / ${total} total`}>
                <Tag color={rate >= 95 ? 'green' : rate >= 80 ? 'orange' : 'red'}>
                  {rate.toFixed(1)}%
                </Tag>
              </Tooltip>
            </Space>
            <Space size={4} style={{ fontSize: '12px' }}>
              <Text type="success">
                <CheckCircleOutlined /> {formatCompactNumber(successful)}
              </Text>
              <Text type="danger">
                <CloseCircleOutlined /> {formatCompactNumber(failed)}
              </Text>
            </Space>
          </Space>
        );
      },
    },
    // Environment column
    {
      title: 'Environment',
      key: 'environment',
      width: 130,
      render: (_: unknown, record: Webhook) => (
        <EnvironmentBadge environmentId={record.environmentId} />
      ),
    },
    {
      title: 'Last Delivery',
      key: 'lastDelivery',
      width: 200,
      render: (_: unknown, record: Webhook) =>
        record.lastSuccessAt ? (
          <Text type="secondary" style={{ fontSize: '12px' }}>{formatDateTime(record.lastSuccessAt)}</Text>
        ) : (
          <Text type="secondary">Never</Text>
        ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 180,
      render: (_: unknown, record: Webhook) => {
        const status = getWebhookStatus(record);
        const isCircuitOpen = record.circuitBreakerOpen;
        const canModify = canModifyWebhook(record);
        const modifyTooltip = canModify ? undefined : 'Only admins can modify production/global webhooks';
        return (
          <Space size="small">
            {/* Edit button - restricted by environment */}
            <Tooltip title={canModify ? "Edit Webhook" : modifyTooltip}>
              <Button
                type="text"
                size="small"
                icon={<EditOutlined />}
                disabled={!canModify}
                onClick={(e) => {
                  e.stopPropagation();
                  router.push(`/settings/webhooks/${record.webhookId}`);
                }}
              />
            </Tooltip>
            <Tooltip title="Test Webhook">
              <Button
                type="text"
                size="small"
                icon={<ThunderboltOutlined />}
                loading={testingWebhook === record.webhookId}
                onClick={(e) => {
                  e.stopPropagation();
                  handleTestWebhook(record.webhookId);
                }}
              />
            </Tooltip>
            {isCircuitOpen ? (
              <Tooltip title={canModify ? "Reset Circuit Breaker" : modifyTooltip}>
                <Button
                  type="text"
                  size="small"
                  danger
                  icon={<ReloadOutlined />}
                  disabled={!canModify}
                  loading={resettingCircuitBreaker === record.webhookId}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleResetCircuitBreaker(record.webhookId);
                  }}
                />
              </Tooltip>
            ) : (
              <Tooltip title={canModify ? (status === 'active' ? 'Disable' : 'Enable') : modifyTooltip}>
                <Button
                  type="text"
                  size="small"
                  danger={status === 'active'}
                  disabled={!canModify}
                  style={status !== 'active' && canModify ? { color: '#52c41a' } : undefined}
                  icon={status === 'active' ? <StopOutlined /> : <CheckCircleOutlined />}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleToggleStatus(record.webhookId, record.enabled);
                  }}
                />
              </Tooltip>
            )}
            <Tooltip title={canModify ? "Delete Webhook" : modifyTooltip}>
              <Button
                type="text"
                size="small"
                danger
                disabled={!canModify}
                icon={<DeleteOutlined />}
                onClick={(e) => {
                  e.stopPropagation();
                  handleDeleteWebhook(record.webhookId, record.displayName);
                }}
              />
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  if (isLoading) {
    return (
      <div>
        <Text>Loading...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  // Apply filters (search, status, environment)
  const filteredWebhooks = webhooks.filter((w) => {
    // Search filter
    if (searchText) {
      const search = searchText.toLowerCase();
      const matchesSearch =
        w.displayName.toLowerCase().includes(search) ||
        w.webhookId.toLowerCase().includes(search) ||
        w.url.toLowerCase().includes(search) ||
        (w.description && w.description.toLowerCase().includes(search));
      if (!matchesSearch) return false;
    }
    // Status filter
    const statusMatch = statusFilter === 'all' || getWebhookStatus(w) === statusFilter;
    if (!statusMatch) return false;

    // Environment filter
    if (environmentFilter !== 'all') {
      const webhookEnv = w.environmentId;
      if (environmentFilter === 'global') {
        // Global = null/undefined environment
        if (webhookEnv) return false;
      } else if (environmentFilter === 'staging' || environmentFilter === 'production') {
        if (webhookEnv !== environmentFilter) return false;
      }
    }

    return true;
  });

  // Stats
  const activeCount = webhooks.filter(w => w.enabled && !w.circuitBreakerOpen).length;
  const errorCount = webhooks.filter(w => w.circuitBreakerOpen).length;

  return (
    <>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <Title level={2} style={{ marginBottom: '8px' }}>
              <ApiOutlined style={{ marginRight: 8, color: '#722ed1' }} />
              Webhooks
            </Title>
            <Text type="secondary">Manage HTTP endpoints for approval notifications</Text>
          </div>
          <Space>
            <Button icon={<ReloadOutlined />} size="large" onClick={fetchWebhooks} loading={loading}>
              Refresh
            </Button>
            {/* Navigate to new webhook page */}
            <Button type="primary" icon={<PlusOutlined />} size="large" onClick={() => router.push('/settings/webhooks/new')}>
              Add Webhook
            </Button>
          </Space>
        </div>

        {/* Stats - aligned with webhook detail page styling */}
        <Row gutter={[16, 16]}>
          <Col xs={12} sm={8} md={6}>
            <Card>
              <Statistic
                title="Total Webhooks"
                value={webhooks.length}
                prefix={<ApiOutlined />}
              />
            </Card>
          </Col>
          <Col xs={12} sm={8} md={6}>
            <Card>
              <Statistic
                title="Active"
                value={activeCount}
                valueStyle={{ color: '#52c41a' }}
                prefix={<CheckCircleOutlined />}
              />
            </Card>
          </Col>
          {errorCount > 0 && (
            <Col xs={12} sm={8} md={6}>
              <Card style={{ borderColor: '#ff4d4f' }}>
                <Statistic
                  title="Errors"
                  value={errorCount}
                  valueStyle={{ color: '#ff4d4f' }}
                  prefix={<WarningOutlined />}
                />
              </Card>
            </Col>
          )}
        </Row>

        {/* Filters & Table */}
        <Card>
          <Row gutter={[16, 16]} style={{ marginBottom: '16px' }}>
            <Col xs={24} sm={12} md={8}>
              <Input
                placeholder="Search by name, ID, or URL..."
                prefix={<SearchOutlined style={{ color: '#bfbfbf' }} />}
                value={searchText}
                onChange={e => setSearchText(e.target.value)}
                allowClear
              />
            </Col>
            <Col xs={12} sm={6} md={4}>
              <Select value={statusFilter} onChange={setStatusFilter} style={{ width: '100%' }}>
                <Option value="all">All Status</Option>
                <Option value="active">Active</Option>
                <Option value="inactive">Inactive</Option>
                <Option value="error">Error</Option>
              </Select>
            </Col>
            {/* Environment filter */}
            <Col xs={12} sm={6} md={4}>
              <Select value={environmentFilter} onChange={setEnvironmentFilter} style={{ width: '100%' }}>
                <Option value="all">All Environments</Option>
                <Option value="global">Global</Option>
                <Option value="staging">Staging Only</Option>
                <Option value="production">Production Only</Option>
              </Select>
            </Col>
            <Col xs={24} sm={24} md={8} style={{ textAlign: 'right' }}>
              <Text type="secondary">
                Showing {filteredWebhooks.length} of {webhooks.length} webhooks
              </Text>
            </Col>
          </Row>

          {webhooks.length === 0 && !loading ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Space direction="vertical" size="small">
                  <Title level={4} style={{ marginTop: '16px' }}>No webhooks yet</Title>
                  <Text type="secondary">
                    Create a webhook to receive approval notifications via HTTP
                  </Text>
                </Space>
              }
            >
              <Button type="primary" icon={<PlusOutlined />} onClick={() => router.push('/settings/webhooks/new')}>
                Create Your First Webhook
              </Button>
            </Empty>
          ) : (
            <Table
              columns={columns}
              dataSource={filteredWebhooks}
              rowKey="webhookId"
              loading={loading}
              pagination={{
                defaultPageSize: 10,
                showSizeChanger: true,
                pageSizeOptions: ['10', '25', '50', '100'],
                showTotal: (total) => `Total ${total} webhooks`,
              }}
            />
          )}
        </Card>
      </Space>
    </>
  );
}
