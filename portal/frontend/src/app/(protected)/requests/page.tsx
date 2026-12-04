'use client';

/**
 * Requests Page
 *
 * Displays approval request history:
 * - List of all approval requests (pending, approved, rejected, timed out)
 * - Search and filter by status, project, date range
 * - View request details
 * - Export requests to CSV
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Typography,
  Card,
  Table,
  Space,
  Button,
  Select,
  DatePicker,
  Tag,
  Spin,
  Empty,
  Modal,
  Descriptions,
  Tabs,
  Badge,
  Tooltip,
  App,
} from 'antd';
import {
  AuditOutlined,
  ReloadOutlined,
  DownloadOutlined,
  FilterOutlined,
  EyeOutlined,
  FileSearchOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ClockCircleOutlined,
  SyncOutlined,
  MinusCircleOutlined,
  MailOutlined,
  SlackOutlined,
  ApiOutlined,
  RedoOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import api from '@/services/api-client';
import type { ApproverListResponse } from '@/types/approver';
import { useTimezone } from '@/hooks/useTimezone';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';

dayjs.extend(relativeTime);

const { Title, Text, Paragraph } = Typography;
const { RangePicker } = DatePicker;
const { Option } = Select;
const { TabPane } = Tabs;

interface ApprovalRequest {
  id: string;
  projectId: string;
  projectName: string;
  environment: string;
  // Added 'failed' status for System Approver delivery failures
  status: 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled' | 'failed';
  title: string;
  description: string;
  urgency: 'critical' | 'standard' | 'extended';
  requestedAt: string;
  expiresAt: string;
  decidedAt: string | null;
  decidedBy: string | null;
  decisionReason: string | null;
  // Failure reason for failed requests
  failureReason: string | null;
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
    actor: string;  // Backend sends 'actor' not 'user'
    details: string | Record<string, any>;
  }>;
  approvers: ApproverDetailType[];
}

// Delivery history interface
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

const statusOptions = [
  { value: 'pending', label: 'Pending', color: 'processing', icon: <SyncOutlined spin /> },
  { value: 'approved', label: 'Approved', color: 'success', icon: <CheckCircleOutlined /> },
  { value: 'rejected', label: 'Rejected', color: 'error', icon: <CloseCircleOutlined /> },
  { value: 'expired', label: 'Expired', color: 'warning', icon: <ClockCircleOutlined /> },
  { value: 'cancelled', label: 'Cancelled', color: 'default', icon: <MinusCircleOutlined /> },
  // Failed status for System Approver delivery failures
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

    // Check if it's an email
    if (decidedBy.includes('@') && decidedBy.includes('.')) {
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

interface Project {
  id: string;
  name: string;
}

// Slack user lookup info (built from approvers channels)
interface SlackUserInfo {
  handle?: string;       // e.g., "mauro"
  displayName?: string;  // e.g., "Mauro Stooj"
}

type SlackLookupMap = Map<string, SlackUserInfo>;

export default function RequestsPage(): React.JSX.Element {
  const { formatDateTime } = useTimezone();
  const { message, modal } = App.useApp();
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [requests, setRequests] = useState<ApprovalRequest[]>([]);
  const [nextToken, setNextToken] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [projectFilter, setProjectFilter] = useState<string | null>(null);
  const [environmentFilter, setEnvironmentFilter] = useState<string | null>(null);
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);
  const [pageSize] = useState(50);
  const [projects, setProjects] = useState<Project[]>([]);
  const [resetTrigger, setResetTrigger] = useState(0);

  // Detail modal state
  const [detailModalVisible, setDetailModalVisible] = useState(false);
  const [selectedRequest, setSelectedRequest] = useState<RequestDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // Delivery history state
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

  const fetchRequests = useCallback(async (loadMore = false, token?: string | null) => {
    if (loadMore) {
      setLoadingMore(true);
    } else {
      setLoading(true);
      setRequests([]);
    }

    try {
      const params: Record<string, string> = {
        limit: String(pageSize),
      };

      if (loadMore && token) {
        params.nextToken = token;
      }

      if (statusFilter) {
        params.status = statusFilter;
      }
      if (projectFilter) {
        params.projectId = projectFilter;
      }
      if (environmentFilter) {
        params.environment = environmentFilter;
      }
      if (dateRange) {
        params.startDate = dateRange[0].startOf('day').toISOString();
        params.endDate = dateRange[1].endOf('day').toISOString();
      }

      const response = await api.get('/requests', { params });

      if (loadMore) {
        setRequests(prev => [...prev, ...response.data.requests]);
      } else {
        setRequests(response.data.requests);
      }
      setNextToken(response.data.nextToken);
    } catch (error) {
      console.error('Failed to fetch requests:', error);
      message.error('Failed to load requests');
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [pageSize, statusFilter, projectFilter, environmentFilter, dateRange]);

  // Initial fetch and refetch when filters change (or reset triggered)
  useEffect(() => {
    fetchRequests(false);
  }, [statusFilter, projectFilter, environmentFilter, dateRange, pageSize, resetTrigger]);

  // Defer project fetch to first dropdown open
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [projectsLoading, setProjectsLoading] = useState(false);

  const handleProjectDropdownOpen = useCallback(async (open: boolean) => {
    if (open && !projectsLoaded) {
      setProjectsLoading(true);
      try {
        const response = await api.get('/projects');
        const projectList = response.data.projects || response.data;
        setProjects(
          projectList.map((p: any) => ({
            id: p.id || p.projectId,
            name: p.name || p.projectName,
          }))
        );
        setProjectsLoaded(true);
      } catch (error) {
        console.error('Failed to fetch projects:', error);
      } finally {
        setProjectsLoading(false);
      }
    }
  }, [projectsLoaded]);


  const handleViewDetail = async (requestId: string) => {
    setLoadingDetail(true);
    setDetailModalVisible(true);
    setDeliveryHistory([]); // Reset delivery history
    try {
      const response = await api.get(`/requests/${requestId}`);
      setSelectedRequest(response.data);

      // Fetch Slack lookup + delivery history in parallel (lazy, first modal open only)
      fetchSlackLookup();
      fetchDeliveryHistory(requestId);
    } catch (error) {
      console.error('Failed to fetch request detail:', error);
      message.error('Failed to load request details');
      setDetailModalVisible(false);
    } finally {
      setLoadingDetail(false);
    }
  };

  // Fetch delivery history for a request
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

  // Admin retry handler
  const handleRetryRequest = async (requestId: string) => {
    setRetryingRequestId(requestId);
    try {
      await api.post(`/requests/${requestId}/retry`, {});
      message.success('Request retry queued successfully');
      // Refresh request detail and list
      handleViewDetail(requestId);
      fetchRequests(false);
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
          setDetailModalVisible(false);
          setSelectedRequest(null);
          fetchRequests(false);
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

  const handleExportCSV = async () => {
    try {
      const params: Record<string, string> = {};
      if (statusFilter) params.status = statusFilter;
      if (projectFilter) params.projectId = projectFilter;
      if (environmentFilter) params.environment = environmentFilter;
      if (dateRange) {
        params.startDate = dateRange[0].startOf('day').toISOString();
        params.endDate = dateRange[1].endOf('day').toISOString();
      }

      const response = await api.get('/requests/export/csv', {
        params,
        responseType: 'blob',
      });

      // Create download link
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.download = `requests-export-${dayjs().format('YYYY-MM-DD')}.csv`;
      link.click();
      window.URL.revokeObjectURL(url);

      message.success('Requests exported successfully (up to 10,000 entries)');
    } catch (error) {
      console.error('Failed to export requests:', error);
      message.error('Failed to export requests');
    }
  };

  const handleReset = () => {
    setStatusFilter(null);
    setProjectFilter(null);
    setEnvironmentFilter(null);
    setDateRange(null);
    setNextToken(null);
    // Increment resetTrigger to force useEffect to refetch (even if filters already null)
    setResetTrigger(prev => prev + 1);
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
      title: 'Project',
      key: 'project',
      width: 200,
      render: (_: any, record: ApprovalRequest) => (
        <Space direction="vertical" size={0}>
          <Text style={{ fontSize: '13px' }}>{record.projectName}</Text>
          <Text type="secondary" style={{ fontSize: '11px' }}>
            {record.projectId}
          </Text>
        </Space>
      ),
    },
    {
      title: 'Environment',
      dataIndex: 'environment',
      key: 'environment',
      width: 120,
      render: (env: string) => (
        <EnvironmentBadge environmentId={env as any} />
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
      render: (_: any, record: ApprovalRequest) => (
        <Space size={0}>
          <Tooltip title="View Details">
            <Button
              type="text"
              icon={<EyeOutlined />}
              onClick={() => handleViewDetail(record.id)}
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

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div>
        <Title level={2}>
          <AuditOutlined /> Approval Requests
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          Search and export approval request history across all projects.
          For project-specific activity, visit the project details page.
        </Paragraph>
      </div>

      {/* Filters */}
      <Card>
        <Space wrap size="middle">
          <Space>
            <FilterOutlined />
            <Text strong>Filters:</Text>
          </Space>

          <Select
            placeholder="Status"
            style={{ width: 150 }}
            allowClear
            value={statusFilter}
            onChange={setStatusFilter}
          >
            {statusOptions.map((option) => (
              <Option key={option.value} value={option.value}>
                <Space>
                  {option.icon}
                  {option.label}
                </Space>
              </Option>
            ))}
          </Select>

          <Select
            placeholder="Search projects..."
            style={{ width: 260 }}
            allowClear
            value={projectFilter}
            onChange={setProjectFilter}
            showSearch
            loading={projectsLoading}
            onDropdownVisibleChange={handleProjectDropdownOpen}
            filterOption={(input, option) => {
              const project = projects.find(p => p.id === option?.value);
              if (!project) return false;
              const searchLower = input.toLowerCase();
              return (
                project.name.toLowerCase().includes(searchLower) ||
                project.id.toLowerCase().includes(searchLower)
              );
            }}
            optionLabelProp="label"
          >
            {projects.map((project) => (
              <Option
                key={project.id}
                value={project.id}
                label={project.name}
              >
                <Space direction="vertical" size={0}>
                  <Text>{project.name}</Text>
                  <Text type="secondary" style={{ fontSize: '11px' }}>
                    {project.id}
                  </Text>
                </Space>
              </Option>
            ))}
          </Select>

          <Select
            placeholder="Environment"
            style={{ width: 150 }}
            allowClear
            value={environmentFilter}
            onChange={setEnvironmentFilter}
          >
            <Option value="staging">Staging</Option>
            <Option value="production">Production</Option>
          </Select>

          <RangePicker
            value={dateRange}
            onChange={(dates) => setDateRange(dates as [dayjs.Dayjs, dayjs.Dayjs] | null)}
          />

          <Button icon={<ReloadOutlined />} onClick={handleReset}>
            Reset
          </Button>

          <Button
            type="primary"
            icon={<DownloadOutlined />}
            onClick={handleExportCSV}
          >
            Export CSV
          </Button>
        </Space>
      </Card>

      {/* Requests Table */}
      <Card>
        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
          </div>
        ) : requests.length === 0 ? (
          <Empty
            image={<FileSearchOutlined style={{ fontSize: 64, color: '#bfbfbf' }} />}
            description={
              <Space direction="vertical">
                <Text strong>No requests found</Text>
                <Text type="secondary">
                  {statusFilter || environmentFilter || dateRange
                    ? 'Try adjusting your filters'
                    : 'Requests will appear here once your applications start using the Lassare Gateway'}
                </Text>
              </Space>
            }
          />
        ) : (
          <>
          <Table
            columns={columns}
            dataSource={requests}
            rowKey="id"
            pagination={false}
            size="middle"
            scroll={{ x: 1000 }}
          />
          {nextToken && (
            <div style={{ textAlign: 'center', marginTop: 16 }}>
              <Button
                onClick={() => fetchRequests(true, nextToken)}
                loading={loadingMore}
              >
                Load More
              </Button>
            </div>
          )}
          <div style={{ textAlign: 'center', marginTop: 8 }}>
            <Text type="secondary">Showing {requests.length} requests</Text>
          </div>
        </>
        )}
      </Card>

      {/* Request Detail Modal */}
      <Modal
        title={
          <Space>
            <FileSearchOutlined />
            Request Details
          </Space>
        }
        open={detailModalVisible}
        onCancel={() => {
          setDetailModalVisible(false);
          setSelectedRequest(null);
        }}
        footer={
          selectedRequest ? (
            <Space>
              {/* Retry button for pending+blocked or failed requests */}
              {(selectedRequest.request.status === 'failed' || (selectedRequest.request.status === 'pending' && selectedRequest.request.deliveryBlocked)) && retryingRequestId !== selectedRequest.request.id && (
                <Tooltip title="Retry notification delivery for this request">
                  <Button
                    icon={<RedoOutlined />}
                    onClick={() => handleRetryRequest(selectedRequest.request.id)}
                  >
                    Retry Delivery
                  </Button>
                </Tooltip>
              )}
              {retryingRequestId === selectedRequest.request.id && (
                <Button icon={<SyncOutlined spin />} disabled>
                  Retrying...
                </Button>
              )}
              {/* Cancel button for pending requests */}
              {selectedRequest.request.status === 'pending' && (
                <Tooltip title="Cancel this pending request">
                  <Button
                    danger
                    icon={<CloseCircleOutlined />}
                    onClick={() => handleCancelRequest(selectedRequest.request.id)}
                  >
                    Cancel Request
                  </Button>
                </Tooltip>
              )}
              <Button onClick={() => setDetailModalVisible(false)}>Close</Button>
            </Space>
          ) : null
        }
        width={1000}
      >
        {loadingDetail ? (
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
          </div>
        ) : selectedRequest ? (
          <Tabs defaultActiveKey="overview">
            <TabPane tab="Overview" key="overview">
              <Descriptions column={2} bordered size="small" labelStyle={{ width: 100 }} contentStyle={{ minWidth: 150 }}>
                <Descriptions.Item label="Request ID" span={2}>
                  <Text copyable>{selectedRequest.request.id}</Text>
                </Descriptions.Item>
                <Descriptions.Item label="Title" span={2}>
                  <Text strong>{selectedRequest.request.title || 'Approval Request'}</Text>
                </Descriptions.Item>
                <Descriptions.Item label="Project">
                  {selectedRequest.request.projectName}
                </Descriptions.Item>
                <Descriptions.Item label="Environment">
                  <EnvironmentBadge environmentId={selectedRequest.request.environment as any} />
                </Descriptions.Item>
                <Descriptions.Item label="Status">
                  {getStatusTag(selectedRequest.request.status)}
                </Descriptions.Item>
                <Descriptions.Item label="Urgency">
                  {getUrgencyTag(selectedRequest.request.urgency)}
                </Descriptions.Item>
                {selectedRequest.request.description && (
                  <Descriptions.Item label="Description" span={2}>
                    {selectedRequest.request.description}
                  </Descriptions.Item>
                )}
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
                {selectedRequest.request.decisionReason && (
                  <Descriptions.Item label="Rejection Reason" span={2}>
                    <Text type="danger">{selectedRequest.request.decisionReason}</Text>
                  </Descriptions.Item>
                )}
                {/* Show failure reason for failed requests */}
                {selectedRequest.request.status === 'failed' && selectedRequest.request.failureReason && (
                  <Descriptions.Item label="Failure Reason" span={2}>
                    <Text type="danger">{selectedRequest.request.failureReason}</Text>
                  </Descriptions.Item>
                )}
              </Descriptions>
            </TabPane>

            <TabPane tab="Payload" key="payload">
              <Card size="small">
                {selectedRequest.payload && Object.keys(selectedRequest.payload).length > 0 ? (
                  <pre style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: '12px' }}>
                    {JSON.stringify(selectedRequest.payload, null, 2)}
                  </pre>
                ) : (
                  <Empty description="No payload data" />
                )}
              </Card>
            </TabPane>

            <TabPane tab="Decision Log" key="log">
              {!selectedRequest.decisionLog || !Array.isArray(selectedRequest.decisionLog) || selectedRequest.decisionLog.length === 0 ? (
                <Empty description="No decision log entries" />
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
            </TabPane>

            {/* Delivery History Tab */}
            <TabPane tab="Delivery History" key="deliveries">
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
            </TabPane>
          </Tabs>
        ) : null}
      </Modal>
    </Space>
  );
}
