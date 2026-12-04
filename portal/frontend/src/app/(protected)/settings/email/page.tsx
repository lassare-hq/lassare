/**
 * Email Settings Page
 *
 * Email Connector - Custom domain management for email notifications.
 *
 * Features:
 * - View default @lassare.com email configuration
 * - Add/verify/remove custom email domains
 * - DNS record instructions for domain verification
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import {
  Card,
  Button,
  Table,
  Space,
  Tag,
  Typography,
  Tooltip,
  Input,
  App,
  Empty,
  Row,
  Col,
  Statistic,
  Alert,
  Form,
  Modal,
} from 'antd';
import {
  MailOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  DeleteOutlined,
  SettingOutlined,
  CopyOutlined,
  ExclamationCircleOutlined,
  LoadingOutlined,
  StarOutlined,
  EditOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import { useTimezone } from '@/hooks/useTimezone';
import api from '@/services/api-client';
import DNSInstructions from '@/components/settings/DNSInstructions';

const { Title, Text, Paragraph } = Typography;

interface EmailDomain {
  domain: string;
  status: 'pending' | 'verifying' | 'verified' | 'failed';
  from_address: string;
  is_default: boolean;
  created_at: string;
  verified_at: string | null;
  verification_error: string | null;
  dns_records: {
    spf_host: string;
    spf_value: string;
    dkim_host: string;
    dkim_value: string;
  } | null;
}

interface EmailConfig {
  default_domain: string;
  default_from_address: string;
  custom_domains: EmailDomain[];
  has_custom_domain: boolean;
}

interface DNSInstructionsData {
  domain: string;
  spf_record: { type: string; host: string; value: string };
  dkim_records: { type: string; host: string; value: string; description: string }[];
  verification_status: string;
  instructions: string;
}

export default function EmailSettingsPage(): React.JSX.Element | null {
  const { message, modal } = App.useApp();
  const { user, isAuthenticated, isLoading } = useAuth();
  const { formatDateTime } = useTimezone();

  const [config, setConfig] = useState<EmailConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [dnsModalOpen, setDnsModalOpen] = useState(false);
  const [selectedDomain, setSelectedDomain] = useState<string | null>(null);
  const [dnsInstructions, setDnsInstructions] = useState<DNSInstructionsData | null>(null);
  const [verifyingDomain, setVerifyingDomain] = useState<string | null>(null);
  const [addingDomain, setAddingDomain] = useState(false);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editingDomain, setEditingDomain] = useState<EmailDomain | null>(null);
  const [updatingPrefix, setUpdatingPrefix] = useState(false);

  const [form] = Form.useForm();
  const [editForm] = Form.useForm();

  const fetchConfig = useCallback(async (showLoading = true) => {
    if (showLoading) setLoading(true);
    try {
      const response = await api.get('/settings/email');
      setConfig(response.data);
    } catch (error: unknown) {
      console.error('Failed to fetch email config:', error);
    } finally {
      if (showLoading) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isAuthenticated && user) {
      fetchConfig();
    }
  }, [isAuthenticated, user, fetchConfig]);

  const handleAddDomain = async (values: { domain: string; from_prefix: string }) => {
    setAddingDomain(true);
    try {
      await api.post('/settings/email/domains', values);
      message.success(`Domain ${values.domain} added successfully`);
      setAddModalOpen(false);
      form.resetFields();
      await fetchConfig(false);

      // Automatically show DNS instructions after adding domain
      handleShowDNS(values.domain);
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      console.error('Failed to add domain:', error);
      message.error(err.response?.data?.detail || 'Failed to add domain');
    } finally {
      setAddingDomain(false);
    }
  };

  const handleVerifyDomain = async (domain: string) => {
    setVerifyingDomain(domain);
    try {
      const response = await api.get(`/settings/email/domains/${domain}/verify`);
      const result = response.data;

      if (result.status === 'verified') {
        message.success(result.message);
        await fetchConfig(false);

        // Ask user if they want to set as default
        modal.confirm({
          title: 'Domain Verified',
          icon: <CheckCircleOutlined style={{ color: '#52c41a' }} />,
          content: `Your domain "${domain}" has been verified. Would you like to set it as your default sending domain?`,
          okText: 'Set as Default',
          cancelText: 'Not Now',
          onOk: () => handleSetDefault(domain),
        });
      } else {
        message.warning(result.message);
        fetchConfig(false);
      }
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      console.error('Failed to verify domain:', error);
      message.error(err.response?.data?.detail || 'Verification failed');
    } finally {
      setVerifyingDomain(null);
    }
  };

  const handleDeleteDomain = async (domain: string) => {
    modal.confirm({
      title: 'Remove Domain',
      icon: <ExclamationCircleOutlined />,
      content: `Are you sure you want to remove "${domain}"? You will no longer be able to send emails from this domain.`,
      okText: 'Remove',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        try {
          await api.delete(`/settings/email/domains/${domain}`);
          message.success('Domain removed');
          fetchConfig(false);
        } catch (error: unknown) {
          const err = error as { response?: { data?: { detail?: string } } };
          console.error('Failed to delete domain:', error);
          message.error(err.response?.data?.detail || 'Failed to remove domain');
        }
      },
    });
  };

  const handleSetDefault = async (domain: string) => {
    try {
      await api.post(`/settings/email/domains/${domain}/default`);
      message.success(`${domain} is now the default sending domain`);
      fetchConfig(false);
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      console.error('Failed to set default:', error);
      message.error(err.response?.data?.detail || 'Failed to set default domain');
    }
  };

  const handleClearDefault = async () => {
    try {
      await api.post('/settings/email/domains/clear-default');
      message.success('Reverted to default lassare.com email');
      fetchConfig(false);
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      console.error('Failed to clear default:', error);
      message.error(err.response?.data?.detail || 'Failed to clear default domain');
    }
  };

  const handleEditPrefix = (domain: EmailDomain) => {
    setEditingDomain(domain);
    // Extract prefix from from_address (e.g., "notifications@example.com" -> "notifications")
    const prefix = domain.from_address.split('@')[0];
    editForm.setFieldsValue({ from_prefix: prefix });
    setEditModalOpen(true);
  };

  const handleUpdatePrefix = async (values: { from_prefix: string }) => {
    if (!editingDomain) return;

    setUpdatingPrefix(true);
    try {
      await api.patch(`/settings/email/domains/${editingDomain.domain}`, values);
      message.success(`Email prefix updated to ${values.from_prefix}@${editingDomain.domain}`);
      setEditModalOpen(false);
      editForm.resetFields();
      setEditingDomain(null);
      await fetchConfig(false);
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      console.error('Failed to update prefix:', error);
      message.error(err.response?.data?.detail || 'Failed to update email prefix');
    } finally {
      setUpdatingPrefix(false);
    }
  };

  const handleShowDNS = async (domain: string) => {
    setSelectedDomain(domain);
    try {
      const response = await api.get(`/settings/email/domains/${domain}/dns`);
      setDnsInstructions(response.data);
      setDnsModalOpen(true);
    } catch (error) {
      console.error('Failed to get DNS instructions:', error);
      message.error('Failed to load DNS instructions');
    }
  };

  const getStatusTag = (status: string) => {
    switch (status) {
      case 'verified':
        return <Tag color="success" icon={<CheckCircleOutlined />}>Verified</Tag>;
      case 'pending':
        return <Tag color="warning" icon={<ExclamationCircleOutlined />}>Pending</Tag>;
      case 'verifying':
        return <Tag color="processing" icon={<LoadingOutlined />}>Verifying</Tag>;
      case 'failed':
        return <Tag color="error" icon={<CloseCircleOutlined />}>Failed</Tag>;
      default:
        return <Tag>{status}</Tag>;
    }
  };

  const columns: ColumnsType<EmailDomain> = [
    {
      title: 'Domain',
      key: 'domain',
      render: (_, record) => (
        <Space direction="vertical" size={0}>
          <Space>
            <MailOutlined style={{ color: '#1890ff' }} />
            <Text strong>{record.domain}</Text>
            {record.is_default && (
              <Tag color="blue" icon={<StarOutlined />}>Default</Tag>
            )}
          </Space>
          <Text type="secondary" style={{ fontSize: '12px' }}>
            From: {record.from_address}
          </Text>
        </Space>
      ),
    },
    {
      title: 'Status',
      key: 'status',
      width: 140,
      render: (_, record) => (
        <Space direction="vertical" size={0}>
          {getStatusTag(record.status)}
          {record.verification_error && (
            <Tooltip title={record.verification_error}>
              <Text type="danger" style={{ fontSize: '11px', cursor: 'help' }}>
                {record.verification_error.length > 30
                  ? `${record.verification_error.substring(0, 30)}...`
                  : record.verification_error}
              </Text>
            </Tooltip>
          )}
        </Space>
      ),
    },
    {
      title: 'Added',
      key: 'created_at',
      width: 160,
      render: (_, record) => (
        <Text type="secondary" style={{ fontSize: '12px' }}>
          {formatDateTime(record.created_at)}
        </Text>
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 220,
      render: (_, record) => (
        <Space size="small">
          {record.status !== 'verified' && (
            <>
              <Tooltip title="View DNS Instructions">
                <Button
                  type="text"
                  size="small"
                  icon={<SettingOutlined />}
                  onClick={() => handleShowDNS(record.domain)}
                />
              </Tooltip>
              <Tooltip title="Verify DNS">
                <Button
                  type="text"
                  size="small"
                  icon={<CheckCircleOutlined />}
                  loading={verifyingDomain === record.domain}
                  onClick={() => handleVerifyDomain(record.domain)}
                />
              </Tooltip>
            </>
          )}
          {record.status === 'verified' && !record.is_default && (
            <Tooltip title="Set as Default">
              <Button
                type="text"
                size="small"
                icon={<StarOutlined />}
                onClick={() => handleSetDefault(record.domain)}
              />
            </Tooltip>
          )}
          {/* Edit prefix hidden for now - all domains use lassare@ prefix
              Keep code for future enterprise mail server feature */}
          {false && (
            <Tooltip title="Edit Sender Address">
              <Button
                type="text"
                size="small"
                icon={<EditOutlined />}
                onClick={() => handleEditPrefix(record)}
              />
            </Tooltip>
          )}
          <Tooltip title="Remove Domain">
            <Button
              type="text"
              size="small"
              danger
              icon={<DeleteOutlined />}
              onClick={() => handleDeleteDomain(record.domain)}
            />
          </Tooltip>
        </Space>
      ),
    },
  ];

  if (isLoading || !config) {
    return (
      <div style={{ textAlign: 'center', padding: '50px' }}>
        <LoadingOutlined style={{ fontSize: 32 }} />
        <Text style={{ display: 'block', marginTop: 16 }}>Loading email settings...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  const verifiedCount = config.custom_domains.filter(d => d.status === 'verified').length;
  const pendingCount = config.custom_domains.filter(d => d.status === 'pending' || d.status === 'failed').length;
  const customDefaultDomain = config.custom_domains.find(d => d.is_default && d.status === 'verified');
  const hasCustomDefault = !!customDefaultDomain;

  return (
    <>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <Title level={2} style={{ marginBottom: '8px' }}>
              <MailOutlined style={{ marginRight: 8, color: '#1890ff' }} />
              Email Settings
            </Title>
            <Text type="secondary">Configure email domains for approval notifications</Text>
          </div>
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => fetchConfig()} loading={loading}>
              Refresh
            </Button>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setAddModalOpen(true)}>
              Add Domain
            </Button>
          </Space>
        </div>

        {/* Current Email Configuration */}
        <Alert
          message={hasCustomDefault ? "Custom Email Domain Active" : "Default Email Configuration"}
          description={
            hasCustomDefault ? (
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                <Text>
                  Approval notifications are sent from{' '}
                  <Text code strong>{customDefaultDomain.from_address}</Text>
                  <Text type="secondary"> (via your custom domain)</Text>
                </Text>
                <Button size="small" onClick={handleClearDefault}>
                  Use Default (lassare.com)
                </Button>
              </div>
            ) : (
              <Space direction="vertical" size={4}>
                <Text>
                  Approval notifications are sent from{' '}
                  <Text code strong>notifications@lassare.com</Text>
                </Text>
                <Text type="secondary">
                  Add a custom domain to send emails from your own address
                </Text>
              </Space>
            )
          }
          type={hasCustomDefault ? "success" : "info"}
          showIcon
          icon={<MailOutlined />}
        />

        {hasCustomDefault && (
          <Alert
            message={
              <Text type="secondary" style={{ fontSize: '13px' }}>
                <strong>Note:</strong> Custom domains apply to approval notification emails only.
                System emails from Lassare (approver verification, account notifications)
                are always sent from <Text code>@lassare.com</Text>.
              </Text>
            }
            type="info"
            showIcon={false}
            style={{ marginTop: '-8px', background: 'transparent', border: 'none' }}
          />
        )}

        {/* Stats */}
        <Row gutter={[16, 16]}>
          <Col xs={12} sm={8} md={6}>
            <Card>
              <Statistic
                title="Custom Domains"
                value={config.custom_domains.length}
                prefix={<MailOutlined />}
              />
            </Card>
          </Col>
          <Col xs={12} sm={8} md={6}>
            <Card>
              <Statistic
                title="Verified"
                value={verifiedCount}
                valueStyle={{ color: '#52c41a' }}
                prefix={<CheckCircleOutlined />}
              />
            </Card>
          </Col>
          {pendingCount > 0 && (
            <Col xs={12} sm={8} md={6}>
              <Card style={{ borderColor: '#faad14' }}>
                <Statistic
                  title="Pending Verification"
                  value={pendingCount}
                  valueStyle={{ color: '#faad14' }}
                  prefix={<ExclamationCircleOutlined />}
                />
              </Card>
            </Col>
          )}
        </Row>

        {/* Domains Table */}
        <Card title="Custom Domains">
          {config.custom_domains.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={
                <Space direction="vertical" size="small">
                  <Title level={4} style={{ marginTop: '16px' }}>No custom domains</Title>
                  <Text type="secondary">
                    Add a custom domain to send approval notifications from your own email address
                  </Text>
                </Space>
              }
            >
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setAddModalOpen(true)}>
                Add Your First Domain
              </Button>
            </Empty>
          ) : (
            <Table
              columns={columns}
              dataSource={config.custom_domains}
              rowKey="domain"
              pagination={false}
            />
          )}
        </Card>
      </Space>

      {/* Add Domain Modal */}
      <Modal
        title="Add Custom Domain"
        open={addModalOpen}
        onCancel={() => {
          setAddModalOpen(false);
          form.resetFields();
        }}
        footer={null}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={handleAddDomain}
          initialValues={{ from_prefix: 'lassare' }}
        >
          <Form.Item
            name="domain"
            label="Domain"
            rules={[
              { required: true, message: 'Please enter a domain' },
              {
                pattern: /^[a-z0-9][a-z0-9-]*[a-z0-9](\.[a-z0-9][a-z0-9-]*[a-z0-9])+$/i,
                message: 'Please enter a valid domain (e.g., example.com)',
              },
            ]}
            extra={<>Emails will be sent from <strong>lassare@yourdomain.com</strong></>}
          >
            <Input placeholder="example.com" />
          </Form.Item>

          {/* from_prefix field hidden - all domains use "lassare" prefix
              Keep for future enterprise mail server feature */}
          <Form.Item name="from_prefix" hidden>
            <Input />
          </Form.Item>

          <Alert
            message="DNS Configuration Required"
            description="After adding the domain, you'll need to add SPF and DKIM DNS records to verify ownership."
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
          />

          <Form.Item style={{ marginBottom: 0, textAlign: 'right' }}>
            <Space>
              <Button onClick={() => setAddModalOpen(false)}>Cancel</Button>
              <Button type="primary" htmlType="submit" loading={addingDomain}>
                Add Domain
              </Button>
            </Space>
          </Form.Item>
        </Form>
      </Modal>

      {/* DNS Instructions Modal */}
      <Modal
        title={`DNS Setup for ${selectedDomain}`}
        open={dnsModalOpen}
        onCancel={() => {
          setDnsModalOpen(false);
          setDnsInstructions(null);
        }}
        footer={[
          <Button key="close" onClick={() => setDnsModalOpen(false)}>
            Close
          </Button>,
          <Button
            key="verify"
            type="primary"
            loading={verifyingDomain === selectedDomain}
            onClick={() => {
              if (selectedDomain) {
                handleVerifyDomain(selectedDomain);
                setDnsModalOpen(false);
              }
            }}
          >
            Verify DNS
          </Button>,
        ]}
        width={700}
      >
        {dnsInstructions && <DNSInstructions data={dnsInstructions} />}
      </Modal>

      {/* Edit Prefix Modal */}
      <Modal
        title="Edit Sender Address"
        open={editModalOpen}
        onCancel={() => {
          setEditModalOpen(false);
          editForm.resetFields();
          setEditingDomain(null);
        }}
        footer={null}
        destroyOnClose
      >
        <Form
          form={editForm}
          layout="vertical"
          onFinish={handleUpdatePrefix}
        >
          <Form.Item
            name="from_prefix"
            label="Email Prefix"
            rules={[
              { required: true, message: 'Please enter an email prefix' },
              {
                pattern: /^[a-z0-9][a-z0-9._-]*$/i,
                message: 'Please enter a valid prefix (letters, numbers, dots, dashes)',
              },
            ]}
            extra={editingDomain ? `The from address will be: prefix@${editingDomain.domain}` : ''}
          >
            <Input
              placeholder="notifications"
              addonAfter={editingDomain ? `@${editingDomain.domain}` : ''}
            />
          </Form.Item>

          <Form.Item style={{ marginBottom: 0, textAlign: 'right' }}>
            <Space>
              <Button onClick={() => setEditModalOpen(false)}>Cancel</Button>
              <Button type="primary" htmlType="submit" loading={updatingPrefix}>
                Save
              </Button>
            </Space>
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
