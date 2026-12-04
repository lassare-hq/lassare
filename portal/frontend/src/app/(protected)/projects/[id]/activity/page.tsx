/**
 * Project Activity Log Page
 *
 * Display approval request history for a specific project:
 * - All approval requests (pending, approved, rejected, timed out)
 * - Filter by status, date range
 * - View request details
 *
 * This page shows the same data as /requests but filtered by project.
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Card,
  Table,
  Button,
  Typography,
  Spin,
  Space,
  Select,
  DatePicker,
  Tag,
  Empty,
  Modal,
  Descriptions,
  Tabs,
  Badge,
  App,
  Tooltip,
} from 'antd';
import {
  ReloadOutlined,
  HistoryOutlined,
  EyeOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ClockCircleOutlined,
  SyncOutlined,
  MinusCircleOutlined,
  FilterOutlined,
  MailOutlined,
  SlackOutlined,
  ApiOutlined,
  RedoOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import { useTimezone } from '@/hooks/useTimezone';
import api from '@/services/api-client';
import type { ApproverListResponse } from '@/types/approver';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';

dayjs.extend(relativeTime);

const { Title, Text, Paragraph } = Typography;
const { RangePicker } = DatePicker;
const { Option } = Select;

interface ApprovalRequest {
  id: string;
  projectId: string;
  projectName: string;
  environment: string;
  status: 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled' | 'failed';
  title: string;
  description: string;
  urgency: 'critical' | 'standard' | 'extended';
  requestedAt: string;
  expiresAt: string;
  decidedAt: string | null;
  decidedBy: string | null;
  decisionReason: string | null;
  policyId: string | null;
  policyName: string | null;
  notificationChannels: string[] | null;
  // Delivery blocked flag - true when delivery failed and needs admin retry
  deliveryBlocked?: boolean;
}

// Approver with delivery status
interface ApproverDetailType {
  userId: string;
  status: string;
  decisionMadeAt: string | null;
  isPrimary: boolean;
  approverId: string | null;
  deliveryStatus: 'pending' | 'delivered' | 'failed';
  deliveryError: string | null;
}

interface RequestDetail {
  request: ApprovalRequest;
  payload: Record<string, any>;
  decisionLog: Array<{
    timestamp: string;
    event: string;
    actor: string;
    details: string | Record<string, any>;
  }>;
  approvers: ApproverDetailType[];
}

// OBS: Delivery history interface
interface DeliveryRecord {
  timestamp: string;
  channel: string;
  recipient: string;
  status: string;
  errorCode: string | null;
  errorMessage: string | null;
  statusCode: number | null;
  latencyMs: number | null;
  attempt: number;
  messageId: string | null;
}

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
}

// Slack user lookup info (built from approvers channels)
interface SlackUserInfo {
  handle?: string;       // e.g., "mauro"
  displayName?: string;  // e.g., "Mauro Stooj"
}

type SlackLookupMap = Map<string, SlackUserInfo>;

const statusOptions = [
  { value: 'pending', label: 'Pending', color: 'processing', icon: <SyncOutlined spin /> },
  { value: 'approved', label: 'Approved', color: 'success', icon: <CheckCircleOutlined /> },
  { value: 'rejected', label: 'Rejected', color: 'error', icon: <CloseCircleOutlined /> },
  { value: 'expired', label: 'Expired', color: 'warning', icon: <ClockCircleOutlined /> },
  { value: 'cancelled', label: 'Cancelled', color: 'default', icon: <MinusCircleOutlined /> },
  { value: 'failed', label: 'Failed', color: 'error', icon: <CloseCircleOutlined /> },
];

const urgencyOptions = [
  { value: 'critical', label: 'Critical', color: 'red' },
  { value: 'standard', label: 'Standard', color: 'blue' },
  { value: 'extended', label: 'Extended', color: 'default' },
];

const getUrgencyTag = (urgency: string) => {
  const option = urgencyOptions.find((u) => u.value === urgency);
  return (
    <Tag color={option?.color}>
      {option?.label || urgency}
    </Tag>
  );
};

const getStatusTag = (status: string) => {
  const option = statusOptions.find((s) => s.value === status);
  return (
    <Tag color={option?.color} icon={option?.icon}>
      {option?.label || status}
    </Tag>
  );
};

/**
 * Format decidedBy with channel icon (email/Slack).
 * Uses slackLookup to resolve Slack user IDs to handles.
 */
const createFormatDecidedBy = (slackLookup: SlackLookupMap) => {
  const formatDecidedBy = (decidedBy: string | null): React.ReactNode => {
    if (!decidedBy) return null;

    // Check if it's a Slack user ID (starts with slack_user:)
    if (decidedBy.startsWith('slack_user:')) {
      const slackId = decidedBy.replace('slack_user:', '');
      const slackInfo = slackLookup.get(slackId);
      // Priority: @handle > @displayName > @rawId
      let displayValue: string;
      if (slackInfo?.handle) {
        displayValue = slackInfo.handle.startsWith('@') ? slackInfo.handle : `@${slackInfo.handle}`;
      } else if (slackInfo?.displayName) {
        displayValue = `@${slackInfo.displayName}`;
      } else {
        displayValue = `@${slackId}`;
      }
      return (
        <Text copyable={{ text: slackId, tooltips: ['Copy Slack ID', 'Copied!'] }}>
          <Tag icon={<SlackOutlined />} color="purple">
            {displayValue}
          </Tag>
        </Text>
      );
    }

    // Check if it looks like a raw Slack user ID (Uxxxxxxxxxx)
    if (/^U[A-Z0-9]{8,}$/i.test(decidedBy)) {
      const slackInfo = slackLookup.get(decidedBy);
      let displayValue: string;
      if (slackInfo?.handle) {
        displayValue = slackInfo.handle.startsWith('@') ? slackInfo.handle : `@${slackInfo.handle}`;
      } else if (slackInfo?.displayName) {
        displayValue = `@${slackInfo.displayName}`;
      } else {
        displayValue = `@${decidedBy}`;
      }
      return (
        <Text copyable={{ text: decidedBy, tooltips: ['Copy Slack ID', 'Copied!'] }}>
          <Tag icon={<SlackOutlined />} color="purple">
            {displayValue}
          </Tag>
        </Text>
      );
    }

    // Check if it starts with @ (already formatted Slack handle)
    if (decidedBy.startsWith('@')) {
      return (
        <Text copyable={{ text: decidedBy, tooltips: ['Copy Slack ID', 'Copied!'] }}>
          <Tag icon={<SlackOutlined />} color="purple">
            {decidedBy}
          </Tag>
        </Text>
      );
    }

    // Check if it's an email (has @ but not at start, and has a dot)
    if (decidedBy.includes('@') && decidedBy.includes('.') && !decidedBy.startsWith('@')) {
      return (
        <Text copyable={{ text: decidedBy, tooltips: ['Copy Email', 'Copied!'] }}>
          <Tag icon={<MailOutlined />} color="blue">
            {decidedBy}
          </Tag>
        </Text>
      );
    }

    // Default: just show the value
    return <Tag>{decidedBy}</Tag>;
  };
  return formatDecidedBy;
};

/**
 * Format notification channel with icon.
 * Uses slackLookup to resolve Slack user IDs to handles.
 */
const createFormatChannel = (slackLookup: SlackLookupMap) => {
  const formatChannel = (channel: string): React.ReactNode => {
    // Escalation prefix: escalation:email:xxx or escalation:slack_user:xxx
    // Strip prefix and show in orange to distinguish from initial approvers
    if (channel.startsWith('escalation:')) {
      const innerChannel = channel.replace('escalation:', '');
      const innerFormatted = formatChannel(innerChannel);
      // Wrap in orange tag to indicate escalation
      if (React.isValidElement(innerFormatted) && innerFormatted.type === Tag) {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        return React.cloneElement(innerFormatted as React.ReactElement<any>, { color: 'orange' });
      }
      return <Tag color="orange">{innerChannel}</Tag>;
    }

    // Slack user: slack_user:U12345
    if (channel.startsWith('slack_user:')) {
      const userId = channel.replace('slack_user:', '');
      const slackInfo = slackLookup.get(userId);
      // Priority: @handle > @displayName > @rawId
      let displayValue: string;
      if (slackInfo?.handle) {
        displayValue = slackInfo.handle.startsWith('@') ? slackInfo.handle : `@${slackInfo.handle}`;
      } else if (slackInfo?.displayName) {
        displayValue = `@${slackInfo.displayName}`;
      } else {
        displayValue = `@${userId}`;
      }
      // Tooltip: show full info if we have it
      const tooltipParts: string[] = [];
      if (slackInfo?.displayName) tooltipParts.push(slackInfo.displayName);
      if (slackInfo?.handle) tooltipParts.push(`(@${slackInfo.handle.replace(/^@/, '')})`);
      tooltipParts.push(`· ${userId}`);
      const tooltip = tooltipParts.join(' ');

      return (
        <Text copyable={{ text: userId, tooltips: ['Copy Slack ID', 'Copied!'] }}>
          <Tag icon={<SlackOutlined />} color="purple" title={tooltip}>
            {displayValue}
          </Tag>
        </Text>
      );
    }
    // Slack channel: slack:C12345
    if (channel.startsWith('slack:')) {
      const channelId = channel.replace('slack:', '');
      return (
        <Text copyable={{ text: channelId, tooltips: ['Copy Channel ID', 'Copied!'] }}>
          <Tag icon={<SlackOutlined />} color="purple">
            #{channelId}
          </Tag>
        </Text>
      );
    }
    // Generic slack (legacy)
    if (channel === 'slack') {
      return (
        <Tag icon={<SlackOutlined />} color="purple">
          Slack
        </Tag>
      );
    }
    // Webhook: webhook:webhook_abc123
    if (channel.startsWith('webhook:')) {
      const webhookId = channel.replace('webhook:', '');
      return (
        <Text copyable={{ text: webhookId, tooltips: ['Copy Webhook ID', 'Copied!'] }}>
          <Tag icon={<ApiOutlined />} color="cyan">
            {webhookId}
          </Tag>
        </Text>
      );
    }
    // Email: user@example.com
    if (channel === 'email' || channel.includes('@')) {
      const email = channel.includes('@') ? channel : 'Email';
      return (
        <Text copyable={{ text: email, tooltips: ['Copy Email', 'Copied!'] }}>
          <Tag icon={<MailOutlined />} color="blue">
            {email}
          </Tag>
        </Text>
      );
    }
    return <Tag>{channel}</Tag>;
  };
  return formatChannel;
};

export default function ProjectActivityPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { message, modal } = App.useApp();
  const { isAuthenticated, isLoading: authLoading } = useAuth();
  const { setItems: setBreadcrumbs } = useBreadcrumb();
  const { formatDateTime } = useTimezone();

  const [project, setProject] = useState<Project | null>(null);
  const [requests, setRequests] = useState<ApprovalRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedRequest, setSelectedRequest] = useState<RequestDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailModalOpen, setDetailModalOpen] = useState(false);

  // OBS: Delivery history state
  const [deliveryHistory, setDeliveryHistory] = useState<DeliveryRecord[]>([]);
  const [loadingDeliveries, setLoadingDeliveries] = useState(false);

  // Track which request is being retried (to hide button during retry)
  const [retryingRequestId, setRetryingRequestId] = useState<string | null>(null);

  // Slack user lookup (built from approvers, fetched lazily on first detail modal open)
  const [slackLookup, setSlackLookup] = useState<SlackLookupMap>(new Map());
  const [slackLookupLoaded, setSlackLookupLoaded] = useState(false);

  const fetchSlackLookup = useCallback(async () => {
    if (slackLookupLoaded) return;
    try {
      const response = await api.get<ApproverListResponse>('/approvers');
      const lookup = new Map<string, SlackUserInfo>();
      response.data.approvers.forEach(approver => {
        approver.channels?.forEach(channel => {
          if (channel.channelType === 'slack_user' && channel.channelId) {
            lookup.set(channel.channelId, {
              handle: channel.slackHandle,
              displayName: channel.slackDisplayName,
            });
          }
        });
      });
      setSlackLookup(lookup);
      setSlackLookupLoaded(true);
    } catch (error) {
      console.error('Failed to fetch approvers for Slack lookup:', error);
    }
  }, [slackLookupLoaded]);

  // Format channel and decidedBy with Slack lookup
  const formatChannel = createFormatChannel(slackLookup);
  const formatDecidedBy = createFormatDecidedBy(slackLookup);

  // Filters
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs | null, dayjs.Dayjs | null] | null>(null);

  const projectId = params?.id as string;

  // Redirect if not authenticated
  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch project details
  useEffect(() => {
    if (isAuthenticated && projectId) {
      fetchProject();
    }
  }, [isAuthenticated, projectId]);

  // Set custom breadcrumbs when project is loaded
  useEffect(() => {
    if (project) {
      setBreadcrumbs([
        { title: 'Projects', href: '/projects' },
        { title: project.projectName, href: `/projects/${projectId}` },
        { title: 'Activity Log' },
      ]);
    }
  }, [project, projectId, setBreadcrumbs]);


  // Fetch requests when filters change
  useEffect(() => {
    if (isAuthenticated && projectId) {
      fetchRequests();
    }
  }, [isAuthenticated, projectId, statusFilter, dateRange]);

  const fetchProject = async () => {
    try {
      const response = await api.get(`/projects/${projectId}`);
      setProject({
        projectId: response.data.projectId,
        projectName: response.data.projectName,
        environmentId: response.data.environmentId,
      });
    } catch (error: any) {
      console.error('Failed to fetch project:', error);
    }
  };

  const fetchRequests = useCallback(async () => {
    setLoading(true);
    try {
      const params: Record<string, string> = {
        projectId: projectId,
        limit: '100',
      };

      if (statusFilter) {
        params.status = statusFilter;
      }
      if (dateRange && dateRange[0] && dateRange[1]) {
        params.startDate = dateRange[0].toISOString();
        params.endDate = dateRange[1].toISOString();
      }

      const response = await api.get('/requests', { params });
      setRequests(response.data.requests || []);
    } catch (error: any) {
      console.error('Failed to fetch requests:', error);
      message.error('Failed to load activity');
    } finally {
      setLoading(false);
    }
  }, [projectId, statusFilter, dateRange, message]);

  const fetchRequestDetail = async (requestId: string) => {
    setDetailLoading(true);
    setDeliveryHistory([]); // Reset delivery history
    try {
      const response = await api.get(`/requests/${requestId}`);
      setSelectedRequest(response.data);
      setDetailModalOpen(true);

      // Fetch Slack lookup + delivery history in parallel (lazy, first modal open only)
      fetchSlackLookup();
      fetchDeliveryHistory(requestId);
    } catch (error: any) {
      console.error('Failed to fetch request detail:', error);
      message.error('Failed to load request details');
    } finally {
      setDetailLoading(false);
    }
  };

  // OBS: Fetch delivery history for a request
  const fetchDeliveryHistory = async (requestId: string) => {
    setLoadingDeliveries(true);
    try {
      const response = await api.get(`/requests/${requestId}/deliveries`);
      setDeliveryHistory(response.data.deliveries || []);
    } catch (error) {
      console.error('Failed to fetch delivery history:', error);
      // Don't show error message - delivery history is supplemental
    } finally {
      setLoadingDeliveries(false);
    }
  };

  const handleRefresh = () => {
    fetchRequests();
  };

  const handleClearFilters = () => {
    setStatusFilter(null);
    setDateRange(null);
  };

  // Admin retry handler
  const handleRetryRequest = async (requestId: string) => {
    setRetryingRequestId(requestId);
    try {
      await api.post(`/requests/${requestId}/retry`, {});
      message.success('Request retry queued successfully');
      fetchRequestDetail(requestId);
      fetchRequests();
    } catch (error: any) {
      if (error.status === 403) {
        message.error('Admin access required to retry requests');
      } else if (error.status === 400) {
        message.error(error.message || 'Request cannot be retried');
      } else {
        message.error('Failed to retry request');
      }
      console.error('Failed to retry request:', error);
    } finally {
      setRetryingRequestId(null);
    }
  };

  // Admin cancel handler
  const handleCancelRequest = async (requestId: string) => {
    modal.confirm({
      title: 'Cancel Request',
      content: 'Are you sure you want to cancel this request? This action cannot be undone.',
      okText: 'Cancel Request',
      okType: 'danger',
      cancelText: 'Keep Request',
      onOk: async () => {
        try {
          await api.post(`/requests/${requestId}/cancel`, { reason: 'Cancelled by admin' });
          message.success('Request cancelled successfully');
          // Close modal if open and refresh list
          setDetailModalOpen(false);
          setSelectedRequest(null);
          fetchRequests();
        } catch (error: any) {
          if (error.status === 403) {
            message.error('Admin access required to cancel requests');
          } else if (error.status === 400) {
            message.error(error.message || 'Request cannot be cancelled');
          } else {
            message.error('Failed to cancel request');
          }
          console.error('Failed to cancel request:', error);
        }
      },
    });
  };

  const columns: ColumnsType<ApprovalRequest> = [
    {
      title: 'Title / Request ID',
      dataIndex: 'title',
      key: 'title',
      width: 280,
      render: (title: string, record: ApprovalRequest) => (
        <Space direction="vertical" size={0}>
          <Text strong ellipsis style={{ maxWidth: 260 }}>{title || 'Approval Request'}</Text>
          <Text code copyable={{ text: record.id }} style={{ fontSize: '11px' }}>
            {record.id}
          </Text>
        </Space>
      ),
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: 110,
      render: (status: string) => getStatusTag(status),
    },
    {
      title: 'Urgency',
      dataIndex: 'urgency',
      key: 'urgency',
      width: 90,
      render: (urgency: string) => getUrgencyTag(urgency),
    },
    {
      title: 'Requested',
      dataIndex: 'requestedAt',
      key: 'requestedAt',
      width: 140,
      render: (date: string) => (
        <Text style={{ fontSize: '12px' }}>
          {formatDateTime(date)}
        </Text>
      ),
    },
    {
      title: 'Decided By',
      dataIndex: 'decidedBy',
      key: 'decidedBy',
      width: 180,
      ellipsis: true,
      render: (decidedBy: string | null, record: ApprovalRequest) => (
        decidedBy ? (
          <Space direction="vertical" size={0}>
            {formatDecidedBy(decidedBy)}
            {record.decidedAt && (
              <Text type="secondary" style={{ fontSize: '11px' }}>
                {formatDateTime(record.decidedAt, false)}
              </Text>
            )}
          </Space>
        ) : (
          <Text type="secondary">—</Text>
        )
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 100,
      render: (_: unknown, record: ApprovalRequest) => (
        <Space size={0}>
          <Tooltip title="View Details">
            <Button
              type="text"
              icon={<EyeOutlined />}
              onClick={() => fetchRequestDetail(record.id)}
              size="small"
            />
          </Tooltip>
          {/* Cancel for pending requests */}
          {record.status === 'pending' && (
            <Tooltip title="Cancel this request">
              <Button
                type="text"
                danger
                icon={<CloseCircleOutlined />}
                onClick={() => handleCancelRequest(record.id)}
                size="small"
              />
            </Tooltip>
          )}
          {/* Retry for pending+blocked or failed requests (not expired/cancelled) */}
          {(record.status === 'failed' || (record.status === 'pending' && record.deliveryBlocked)) && retryingRequestId !== record.id && (
            <Tooltip title="Retry delivery">
              <Button
                type="text"
                icon={<RedoOutlined />}
                onClick={(e) => {
                  e.stopPropagation();
                  handleRetryRequest(record.id);
                }}
                size="small"
              />
            </Tooltip>
          )}
          {retryingRequestId === record.id && (
            <SyncOutlined spin style={{ marginLeft: 8 }} />
          )}
        </Space>
      ),
    },
  ];

  // Show loading state
  if (authLoading || (loading && requests.length === 0 && !project)) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0' }}>
        <Spin size="large" tip="Loading activity..." />
      </div>
    );
  }

  if (!isAuthenticated) {
    return null;
  }

  const hasFilters = statusFilter || dateRange;

  return (
    <div>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }}>
        <Title level={2} style={{ margin: 0 }}>
          <HistoryOutlined /> Activity Log
        </Title>

        <Button
          icon={<ReloadOutlined />}
          onClick={handleRefresh}
          loading={loading}
        >
          Refresh
        </Button>
      </div>

      {/* Filters */}
      <Card style={{ marginBottom: 16 }}>
        <Space wrap>
          <FilterOutlined />
          <Select
            placeholder="Status"
            allowClear
            style={{ width: 150 }}
            value={statusFilter}
            onChange={setStatusFilter}
          >
            {statusOptions.map((s) => (
              <Option key={s.value} value={s.value}>
                <Space>
                  {s.icon}
                  {s.label}
                </Space>
              </Option>
            ))}
          </Select>

          <RangePicker
            value={dateRange}
            onChange={(dates) => setDateRange(dates)}
            style={{ width: 280 }}
          />

          {hasFilters && (
            <Button type="link" onClick={handleClearFilters}>
              Clear filters
            </Button>
          )}
        </Space>
      </Card>

      {/* Requests table */}
      <Card>
        {requests.length === 0 && !loading ? (
          <Empty
            description="No requests found for this project"
            image={Empty.PRESENTED_IMAGE_SIMPLE}
          >
            <Button onClick={handleRefresh}>Refresh</Button>
          </Empty>
        ) : (
          <Table
            columns={columns}
            dataSource={requests}
            rowKey="id"
            loading={loading}
            pagination={{
              defaultPageSize: 20,
              showSizeChanger: true,
              pageSizeOptions: ['10', '25', '50', '100'],
              showTotal: (total) => `${total} requests`,
            }}
          />
        )}
      </Card>

      {/* Request Detail Modal */}
      <Modal
        title="Request Details"
        open={detailModalOpen}
        onCancel={() => setDetailModalOpen(false)}
        footer={null}
        width={1000}
      >
        {selectedRequest && (
          <Tabs defaultActiveKey="details">
            <Tabs.TabPane tab="Details" key="details">
              <Descriptions column={2} bordered size="small" labelStyle={{ width: 100 }} contentStyle={{ minWidth: 150 }}>
                <Descriptions.Item label="Request ID" span={2}>
                  <Text code copyable>{selectedRequest.request.id}</Text>
                </Descriptions.Item>
                <Descriptions.Item label="Status">
                  {getStatusTag(selectedRequest.request.status)}
                </Descriptions.Item>
                <Descriptions.Item label="Urgency">
                  {getUrgencyTag(selectedRequest.request.urgency)}
                </Descriptions.Item>
                <Descriptions.Item label="Title" span={2}>
                  {selectedRequest.request.title}
                </Descriptions.Item>
                <Descriptions.Item label="Description" span={2}>
                  {selectedRequest.request.description || '—'}
                </Descriptions.Item>
                <Descriptions.Item label="Policy">
                  {selectedRequest.request.policyName || selectedRequest.request.policyId ? (
                    <Space direction="vertical" size={0}>
                      {selectedRequest.request.policyName && (
                        <Text strong>{selectedRequest.request.policyName}</Text>
                      )}
                      {selectedRequest.request.policyId && (
                        <Text type="secondary" code copyable={{ text: selectedRequest.request.policyId }} style={{ fontSize: '12px' }}>
                          {selectedRequest.request.policyId}
                        </Text>
                      )}
                    </Space>
                  ) : (
                    <Text type="secondary">—</Text>
                  )}
                </Descriptions.Item>
                <Descriptions.Item label="Approvers">
                  {/* Use approvers array with delivery status if available, fallback to notificationChannels */}
                  {selectedRequest.approvers && selectedRequest.approvers.length > 0 ? (
                    <Space direction="vertical" size={4}>
                      {selectedRequest.approvers.map((approver, idx) => (
                        <Space key={idx} size={4}>
                          {approver.deliveryStatus === 'failed' ? (
                            <Tooltip title={approver.deliveryError || 'Delivery failed'}>
                              <Tag color="red" icon={<CloseCircleOutlined />}>
                                {approver.userId.includes('@') ? (
                                  <MailOutlined style={{ marginRight: 4 }} />
                                ) : approver.userId.startsWith('slack_user:') ? (
                                  <SlackOutlined style={{ marginRight: 4 }} />
                                ) : approver.userId.startsWith('webhook:') ? (
                                  <ApiOutlined style={{ marginRight: 4 }} />
                                ) : null}
                                {approver.userId.replace('slack_user:', '@').replace('webhook:', '')}
                                <Text type="danger" style={{ marginLeft: 8, fontSize: 10 }}>FAILED</Text>
                              </Tag>
                            </Tooltip>
                          ) : (
                            <React.Fragment>{formatChannel(approver.userId)}</React.Fragment>
                          )}
                        </Space>
                      ))}
                    </Space>
                  ) : selectedRequest.request.notificationChannels && selectedRequest.request.notificationChannels.length > 0 ? (
                    <Space direction="vertical" size={4}>
                      {selectedRequest.request.notificationChannels.map((channel, idx) => (
                        <React.Fragment key={idx}>{formatChannel(channel)}</React.Fragment>
                      ))}
                    </Space>
                  ) : (
                    <Text type="secondary">—</Text>
                  )}
                </Descriptions.Item>
                <Descriptions.Item label="Requested At">
                  {formatDateTime(selectedRequest.request.requestedAt)}
                </Descriptions.Item>
                <Descriptions.Item label="Expires At">
                  <Space direction="vertical" size={2}>
                    <span>{formatDateTime(selectedRequest.request.expiresAt)}</span>
                    {selectedRequest.request.status === 'pending' &&
                      dayjs(selectedRequest.request.expiresAt).isAfter(dayjs()) && (
                        <Tag color="orange">
                          {dayjs(selectedRequest.request.expiresAt).fromNow()}
                        </Tag>
                      )
                    }
                  </Space>
                </Descriptions.Item>
                {selectedRequest.request.decidedBy && (
                  <>
                    <Descriptions.Item label="Decided By">
                      {formatDecidedBy(selectedRequest.request.decidedBy)}
                    </Descriptions.Item>
                    <Descriptions.Item label="Decided At">
                      {formatDateTime(selectedRequest.request.decidedAt)}
                    </Descriptions.Item>
                  </>
                )}
              </Descriptions>
            </Tabs.TabPane>

            <Tabs.TabPane tab="Payload" key="payload">
              <pre style={{
                background: '#f5f5f5',
                padding: 16,
                borderRadius: 4,
                maxHeight: 400,
                overflow: 'auto',
                fontSize: 12,
              }}>
                {JSON.stringify(selectedRequest.payload, null, 2)}
              </pre>
            </Tabs.TabPane>

            <Tabs.TabPane tab={`Decision Log (${selectedRequest.decisionLog.length})`} key="log">
              {selectedRequest.decisionLog.length === 0 ? (
                <Empty description="No events yet" />
              ) : selectedRequest.decisionLog.map((entry, index) => (
                <Card key={index} size="small" style={{ marginBottom: 8 }}>
                  <Space direction="vertical" size={0}>
                    <Space>
                      <Badge status={entry.event === 'approved' ? 'success' : entry.event === 'rejected' ? 'error' : 'default'} />
                      <Text strong>{entry.event.replace(/_/g, ' ').toUpperCase()}</Text>
                      <Text type="secondary">
                        {formatDateTime(entry.timestamp)}
                      </Text>
                    </Space>
                    <Text type="secondary">{entry.actor}</Text>
                    <Text>
                      {typeof entry.details === 'string'
                        ? entry.details
                        : JSON.stringify(entry.details, null, 2)}
                    </Text>
                  </Space>
                </Card>
              ))}
            </Tabs.TabPane>

            {/* OBS: Delivery History Tab */}
            <Tabs.TabPane tab="Delivery History" key="deliveries">
              {loadingDeliveries ? (
                <div style={{ textAlign: 'center', padding: 40 }}>
                  <Spin tip="Loading delivery history..." />
                </div>
              ) : deliveryHistory.length === 0 ? (
                <Empty description="No delivery records" />
              ) : (
                <Table
                  dataSource={deliveryHistory}
                  rowKey={(record) => `${record.timestamp}-${record.channel}-${record.attempt}`}
                  size="small"
                  pagination={{ pageSize: 10 }}
                  columns={[
                    {
                      title: 'Time',
                      dataIndex: 'timestamp',
                      key: 'timestamp',
                      width: 160,
                      render: (ts: string) => formatDateTime(ts),
                    },
                    {
                      title: 'Channel',
                      dataIndex: 'channel',
                      key: 'channel',
                      width: 120,
                      render: (channel: string) => {
                        const colors: Record<string, string> = {
                          email: 'blue',
                          slack: 'purple',
                          webhook: 'cyan',
                          agent_callback: 'orange',
                        };
                        const labels: Record<string, string> = {
                          email: 'EMAIL',
                          slack: 'SLACK',
                          webhook: 'WEBHOOK',
                          agent_callback: 'AGENT',
                        };
                        return (
                          <Tag color={colors[channel] || 'default'}>
                            {labels[channel] || channel.toUpperCase()}
                          </Tag>
                        );
                      },
                    },
                    {
                      title: 'Recipient',
                      dataIndex: 'recipient',
                      key: 'recipient',
                      width: 180,
                      render: (recipient: string) => (
                        <Space size={4}>
                          <Tooltip title={recipient}>
                            <Text style={{ maxWidth: 140, display: 'inline-block' }} ellipsis>
                              {recipient}
                            </Text>
                          </Tooltip>
                          <Typography.Text copyable={{ text: recipient, tooltips: ['Copy', 'Copied!'] }} />
                        </Space>
                      ),
                    },
                    {
                      title: 'Status',
                      dataIndex: 'status',
                      key: 'status',
                      width: 90,
                      render: (status: string) => (
                        <Tag color={status === 'sent' ? 'green' : status === 'failed' ? 'red' : 'orange'}>
                          {status.toUpperCase()}
                        </Tag>
                      ),
                    },
                    {
                      title: 'Latency',
                      dataIndex: 'latencyMs',
                      key: 'latencyMs',
                      width: 80,
                      render: (ms: number | null) => ms ? `${ms.toFixed(0)}ms` : '-',
                    },
                    {
                      title: 'Attempt',
                      dataIndex: 'attempt',
                      key: 'attempt',
                      width: 70,
                      render: (attempt: number) => `#${attempt}`,
                    },
                    {
                      title: 'Error',
                      key: 'error',
                      ellipsis: true,
                      render: (_: unknown, record: DeliveryRecord) =>
                        record.errorMessage ? (
                          <Text type="danger" ellipsis={{ tooltip: record.errorMessage }}>
                            {record.errorCode || 'Error'}: {record.errorMessage}
                          </Text>
                        ) : '-',
                    },
                  ]}
                />
              )}
            </Tabs.TabPane>
          </Tabs>
        )}
      </Modal>
    </div>
  );
}
