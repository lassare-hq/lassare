'use client';

/**
 * Admin Company Details Page
 *
 * Admin company details page.
 *
 * Features:
 * - Comprehensive company information and statistics
 * - Today's request count
 * - Resource counts (users, projects, webhooks, API keys)
 * - Health indicators (DLQ, circuit breakers, errors)
 * - Admin actions (suspend, unsuspend, closure)
 * - Activity log viewer
 *
 * Security:
 * - Requires admin authentication with viewer+ role
 * - Suspend/unsuspend/adjust require operator+ role
 */

import React, { useState, useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import {
  Card,
  Descriptions,
  Tag,
  Button,
  Space,
  Alert,
  Statistic,
  Row,
  Col,
  Table,
  Spin,
  Empty,
  Tabs,
  DatePicker,
  Select,
  App,
  Popconfirm,
  List,
  Modal,
  Form,
  Input,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  ArrowLeftOutlined,
  WarningOutlined,
  CheckCircleOutlined,
  ReloadOutlined,
  HistoryOutlined,
  ThunderboltOutlined,
  DownloadOutlined,
  ProjectOutlined,
  DeleteOutlined,
  ClockCircleOutlined,
  ExclamationCircleOutlined,
  CalendarOutlined,
  UserOutlined,
  TeamOutlined,
  CrownOutlined,
  LockOutlined,
  SwapOutlined,
  StopOutlined,
  FileTextOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { formatAdminDateTime } from '@/utils/admin-format';
import { SuspendButton } from '@/components/admin/SuspendButton';
import { useAdminBreadcrumb } from '@/components/admin/AdminLayout';
import adminApi from '@/services/admin-api-client';

const { TabPane } = Tabs;
const { RangePicker } = DatePicker;
const { Option } = Select;

interface CompanyDetails {
  company_id: string;
  company_name: string;
  owner_email: string;
  created_at: string;
  status: string;
  suspended_at?: string;
  suspended_by?: string;
  suspension_reason?: string;

  // Closure fields
  closure_requested_at?: string;
  closure_effective_at?: string;
  closure_requested_by?: string;
  closure_reason?: string;
  days_until_deletion?: number;

  // Usage
  current_day_count: number;

  // Resources
  total_users: number;
  total_projects: number;
  total_webhooks: number;
  total_api_keys: number;

  // Health
  dlq_entries: number;
  circuit_breakers_open: string[];
  recent_errors: Array<{
    timestamp: string;
    error_type: string;
    message: string;
  }>;

  // Admin notes (internal, only visible to admins)
  adminNotes?: string | null;

  // Integrations (for debugging and engagement insights)
  slack_connected?: boolean;
  slack_workspace_id?: string;
  teams_connected?: boolean;
  teams_tenant_id?: string;
  email_domains?: string[];
  custom_sending_domain?: string;  // Company's verified custom email sending domain
  channel_stats?: {
    email: number;
    slack_user: number;
    slack_channel: number;
    system: number;
  };
  approvers_active?: number;
  approvers_total?: number;
  api_keys_active?: number;
  api_keys_last_used?: string;
  timezone: string;
}

interface ActivityLogEntry {
  timestamp: string;
  event_type: string;
  user_id: string | null;
  user_email: string | null;
  resource_type: string;
  resource_id: string;
  action: string;
  metadata: Record<string, any>;
}

interface ActivityLogResponse {
  company_id: string;
  entries: ActivityLogEntry[];
  total_count: number;
  start_date?: string;
  end_date?: string;
  next_token?: string;
}

interface Project {
  project_id: string;
  project_name: string;
  environment_id: string;
}

// User management interfaces
interface CompanyUser {
  userId: string;
  email: string;
  displayName?: string;
  role: string;
  createdAt: string;
  lastLoginAt?: string;
  status: string;
  isOwner: boolean;
}

export default function CompanyDetailsPage() {
  const router = useRouter();
  const params = useParams();
  const companyId = params?.id as string;
  const { setItems: setBreadcrumbs } = useAdminBreadcrumb();
  const { message, modal } = App.useApp();

  // State
  const [loading, setLoading] = useState(true);
  const [company, setCompany] = useState<CompanyDetails | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Set breadcrumb with company name when loaded
  useEffect(() => {
    if (company?.company_name) {
      setBreadcrumbs([
        { title: 'Companies', href: '/admin/companies' },
        { title: company.company_name },
      ]);
    }
  }, [company?.company_name, setBreadcrumbs]);

  // Activity log state
  const [activityLoading, setActivityLoading] = useState(false);
  const [activityLogs, setActivityLogs] = useState<ActivityLogResponse | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs | null, dayjs.Dayjs | null]>([null, null]);
  const [eventTypeFilter, setEventTypeFilter] = useState<string | null>(null);
  const [projectFilter, setProjectFilter] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeTab, setActiveTab] = useState('overview');

  // Circuit breaker reset state
  const [resettingCircuitBreaker, setResettingCircuitBreaker] = useState<string | null>(null);

  // User management state
  const [users, setUsers] = useState<CompanyUser[]>([]);
  const [usersLoading, setUsersLoading] = useState(false);
  const [adminNotesModalVisible, setAdminNotesModalVisible] = useState(false);
  // Cancel closure modal state
  const [cancelClosureModalVisible, setCancelClosureModalVisible] = useState(false);
  const [cancelClosureReason, setCancelClosureReason] = useState('');

  // Fetch company details
  const fetchCompany = async () => {
    setLoading(true);
    setError(null);

    try {
      // Call real backend API via admin API client
      console.log('[CompanyDetails] Fetching company:', companyId);
      const response = await adminApi.get<CompanyDetails>(`/admin/companies/${companyId}`);
      console.log('[CompanyDetails] Response received:', response.data);
      setCompany(response.data);
      console.log('[CompanyDetails] State updated successfully');
    } catch (err) {
      console.error('[CompanyDetails] Error fetching company:', err);
      setError(err instanceof Error ? err.message : 'Failed to load company');
    } finally {
      setLoading(false);
    }
  };

  // Fetch projects for filter dropdown
  const fetchProjects = async () => {
    if (!companyId) return;

    try {
      const response = await adminApi.get<{ projects: Project[] }>(
        `/admin/companies/${companyId}/projects`
      );
      setProjects(response.data.projects || []);
    } catch (err) {
      console.error('[Projects] Error fetching projects:', err);
      // Don't show error - projects filter is optional
    }
  };

  // Fetch company users
  const fetchUsers = async () => {
    if (!companyId) return;
    setUsersLoading(true);
    try {
      const response = await adminApi.get<{ users: CompanyUser[]; totalCount: number }>(
        `/admin/companies/${companyId}/users`
      );
      setUsers(response.data.users || []);
    } catch (err) {
      console.error('[Users] Error fetching users:', err);
      message.error('Failed to load users');
    } finally {
      setUsersLoading(false);
    }
  };

  // Fetch activity logs (supports Load More via cursor pagination)
  const fetchActivityLogs = async (loadMore = false) => {
    if (!companyId) return;

    setActivityLoading(true);
    setActivityError(null);

    try {
      const params: Record<string, string> = {
        limit: '200',
      };

      if (dateRange[0] && dateRange[1]) {
        params.start_date = dateRange[0].toISOString();
        params.end_date = dateRange[1].toISOString();
      }

      if (eventTypeFilter) {
        params.event_type = eventTypeFilter;
      }

      if (projectFilter) {
        params.project_id = projectFilter;
      }

      // Pass cursor for Load More
      if (loadMore && activityLogs?.next_token) {
        params.cursor = activityLogs.next_token;
      }

      const response = await adminApi.get<ActivityLogResponse>(
        `/admin/companies/${companyId}/activity-logs`,
        { params }
      );

      if (loadMore && activityLogs) {
        // Append new entries to existing ones
        setActivityLogs({
          ...response.data,
          entries: [...activityLogs.entries, ...response.data.entries],
          total_count: activityLogs.entries.length + response.data.entries.length,
        });
      } else {
        setActivityLogs(response.data);
      }
    } catch (err) {
      console.error('[ActivityLog] Error fetching activity logs:', err);
      setActivityError(err instanceof Error ? err.message : 'Failed to load activity logs');
    } finally {
      setActivityLoading(false);
    }
  };

  useEffect(() => {
    if (companyId) {
      fetchCompany();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyId]);

  // Fetch projects when switching to activity tab
  useEffect(() => {
    if (activeTab === 'activity' && companyId && projects.length === 0) {
      fetchProjects();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, companyId]);

  // Fetch users when switching to users tab
  useEffect(() => {
    if (activeTab === 'users' && companyId && users.length === 0) {
      fetchUsers();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, companyId]);

  // Fetch activity logs when tab changes or filters change
  useEffect(() => {
    if (activeTab === 'activity' && companyId) {
      fetchActivityLogs();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, dateRange, eventTypeFilter, projectFilter]);

  // Export activity log to CSV
  const handleExportCSV = () => {
    if (!activityLogs || activityLogs.entries.length === 0) {
      message.warning('No data to export');
      return;
    }

    // Generate CSV
    const headers = ['Timestamp', 'Source', 'Activity', 'User', 'Project', 'Description'];
    const rows = activityLogs.entries.map(entry => {
      const source = entry.metadata?.source || 'admin';
      const projectName = entry.metadata?.project_name || entry.metadata?.project_id || '';
      const description = formatAction(entry.action);
      return [
        dayjs(entry.timestamp).format('YYYY-MM-DD HH:mm:ss'),
        source,
        entry.action,
        entry.user_email || entry.user_id || '',
        projectName,
        description,
      ];
    });

    const csvContent = [
      headers.join(','),
      ...rows.map(row => row.map(cell => `"${String(cell).replace(/"/g, '""')}"`).join(',')),
    ].join('\n');

    // Download
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `activity-log-${companyId}-${dayjs().format('YYYY-MM-DD')}.csv`;
    link.click();
    URL.revokeObjectURL(link.href);

    message.success('Activity log exported successfully');
  };

  // Reset circuit breaker handler
  const handleResetCircuitBreaker = async (webhookId: string) => {
    setResettingCircuitBreaker(webhookId);
    try {
      await adminApi.post(`/admin/companies/${companyId}/webhooks/${webhookId}/reset-circuit-breaker`, {
        reason: 'Admin reset via company details page',
      });
      message.success(`Circuit breaker reset for webhook ${webhookId}`);
      // Refresh company data to update circuit breaker status
      fetchCompany();
    } catch (err: any) {
      console.error('[CircuitBreaker] Reset failed:', err);
      message.error(err?.message || 'Failed to reset circuit breaker');
    } finally {
      setResettingCircuitBreaker(null);
    }
  };

  if (loading) {
    return (
      <div style={{ padding: '24px', textAlign: 'center' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (error || !company) {
    return (
      <div style={{ padding: '24px' }}>
        <Alert
          type="error"
          message="Failed to Load Company"
          description={error || 'Company not found'}
          showIcon
        />
        <Button onClick={() => router.back()} style={{ marginTop: '16px' }}>
          Back to Companies
        </Button>
      </div>
    );
  }

  // Additional safety check - ensure company has all required fields
  if (!company.company_id || !company.company_name) {
    console.error('[CompanyDetails] Invalid company data:', company);
    return (
      <div style={{ padding: '24px' }}>
        <Alert
          type="error"
          message="Invalid Company Data"
          description="Company data is incomplete or malformed"
          showIcon
        />
        <Button onClick={() => router.back()} style={{ marginTop: '16px' }}>
          Back to Companies
        </Button>
      </div>
    );
  }

  // Health status
  const hasHealthIssues =
    company.dlq_entries > 0 ||
    company.circuit_breakers_open.length > 0 ||
    company.recent_errors.length > 0;

  // Error table columns
  type ErrorRecord = {
    timestamp: string;
    error_type: string;
    message: string;
  };

  const errorColumns: ColumnsType<ErrorRecord> = [
    {
      title: "Timestamp",
      dataIndex: 'timestamp',
      key: 'timestamp',
      render: (date: string) => formatAdminDateTime(date),
    },
    {
      title: "Error Type",
      dataIndex: 'error_type',
      key: 'error_type',
      render: (type: string) => <Tag color="red">{type}</Tag>,
    },
    {
      title: "Message",
      dataIndex: 'message',
      key: 'message',
    },
  ];

  // Helper to get color for action type (shared across dashboard, audit log, company details)
  const getActionColor = (action: string): string => {
    const colors: Record<string, string> = {
      // Destructive/Dangerous - account ending (red)
      company_suspend: 'red',
      closure_initiated_by_admin: 'red',
      deletion_expedited_by_admin: 'red',
      account_closure_initiated: 'red',
      expired: 'red',
      // Destructive - removal/revoke (volcano/orange)
      user_disabled: 'volcano',
      dlq_purge: 'volcano',
      api_key_revoked: 'volcano',
      approver_removed: 'volcano',
      approver_verification_revoked: 'volcano',
      team_member_removed: 'volcano',
      webhook_deleted: 'volcano',
      project_deleted: 'volcano',
      policy_deleted: 'volcano',
      // Closure cancelled/extended (orange - warning but not destructive)
      closure_cancelled_by_admin: 'orange',
      closure_extended_by_admin: 'orange',
      account_closure_cancelled: 'orange',
      // Positive/Recovery (green)
      company_unsuspend: 'green',
      user_enabled: 'green',
      decision: 'green',
      approver_verified: 'green',
      // Configuration changes (gold)
      reminder_sent: 'gold',
      // System/Operational (blue/cyan)
      circuit_breaker_reset: 'blue',
      dlq_retry: 'cyan',
      admin_login: 'blue',
      admin_logout: 'blue',
      admin_mfa_setup: 'blue',
      log_verbosity_change: 'blue',
      created: 'blue',
      notification_sent: 'cyan',
      login: 'blue',
      logout: 'blue',
      // Ownership/Access (purple/magenta)
      ownership_transferred: 'purple',
      password_reset_forced: 'magenta',
      escalated: 'volcano',
    };
    return colors[action] || 'default';
  };

  // Helper to format action as human-readable description (includes Gateway events)
  const formatAction = (action: string): string => {
    const descriptions: Record<string, string> = {
      // Admin actions
      company_suspend: 'Company suspended',
      company_unsuspend: 'Company unsuspended',
      circuit_breaker_reset: 'Circuit breaker reset',
      dlq_retry: 'DLQ entries retried',
      dlq_purge: 'DLQ entries purged',
      // Gateway events
      created: 'Approval request created',
      decision: 'Decision made',
      notification_sent: 'Notification sent',
      reminder_sent: 'Reminder sent',
      expired: 'Request expired',
      escalated: 'Request escalated',
    };
    return descriptions[action] || action.replace(/_/g, ' ');
  };

  // Harmonized activity log columns: Timestamp → Source → Request ID → Activity → User → Project → Description
  const activityColumns: ColumnsType<ActivityLogEntry> = [
    {
      title: 'Timestamp',
      dataIndex: 'timestamp',
      key: 'timestamp',
      width: 190,
      render: (date: string) => (
        <span style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>{formatAdminDateTime(date)}</span>
      ),
      sorter: (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
      defaultSortOrder: 'descend',
    },
    {
      title: 'Source',
      key: 'source',
      width: 90,
      render: (_, record: ActivityLogEntry) => {
        const rawSource = record.metadata?.source || 'unknown';
        const resourceId = record.resource_id || '';

        // Infer source from request ID prefix (most reliable)
        // ask_* = MCP question, aprv_* = MCP approve, req_* = Gateway approval
        const isMcp = resourceId.startsWith('ask_') || resourceId.startsWith('aprv_');
        const isGateway = resourceId.startsWith('req_');

        let color = 'default';
        let label = 'Unknown';

        if (isMcp) {
          color = 'cyan';
          label = 'MCP';
        } else if (isGateway || rawSource === 'gateway') {
          color = 'purple';
          label = 'Gateway';
        } else if (rawSource === 'portal_admin') {
          color = 'orange';
          label = 'Lassare';
        } else if (rawSource === 'portal') {
          color = 'blue';
          label = 'Customer';
        }

        return <Tag color={color} style={{ fontSize: 11 }}>{label}</Tag>;
      },
    },
    {
      title: 'Request ID',
      dataIndex: 'resource_id',
      key: 'request_id',
      width: 160,
      render: (resourceId: string, record: ActivityLogEntry) => {
        // Only show for Gateway/MCP events (resource_type === 'approval_request')
        if (record.resource_type !== 'approval_request' || !resourceId) {
          return <span style={{ color: '#999' }}>-</span>;
        }
        return (
          <Typography.Text
            copyable={{ text: resourceId, tooltips: ['Copy', 'Copied!'] }}
            style={{ fontSize: 11 }}
          >
            {resourceId.length > 12 ? `${resourceId.slice(0, 12)}...` : resourceId}
          </Typography.Text>
        );
      },
    },
    {
      title: 'Activity',
      key: 'action',
      width: 200,
      render: (_, record: ActivityLogEntry) => {
        const resourceId = record.resource_id || '';
        const action = record.action;

        const tagStyle = { fontSize: 11, lineHeight: '20px' };

        // Infer activity type from request ID prefix
        // ask_* = MCP question, aprv_* = MCP approve, req_* = Gateway approval
        if (resourceId.startsWith('ask_')) {
          return <Tag color="cyan" style={tagStyle}>QUESTION</Tag>;
        } else if (resourceId.startsWith('aprv_')) {
          return <Tag color="green" style={tagStyle}>APPROVE</Tag>;
        } else if (resourceId.startsWith('req_')) {
          return <Tag color="purple" style={tagStyle}>APPROVAL</Tag>;
        }

        // Default: show raw action for admin/portal events
        const actionText = action.replace(/_/g, ' ').toUpperCase();
        return (
          <Tag
            color={getActionColor(action)}
            style={{ ...tagStyle, whiteSpace: 'normal' }}
          >
            {actionText}
          </Tag>
        );
      },
    },
    {
      title: 'User',
      key: 'user',
      width: 200,
      ellipsis: true,
      render: (_, record: ActivityLogEntry) => {
        const email = record.user_email;
        const userId = record.user_id;
        const resourceId = record.resource_id || '';

        // Determine if this is an admin action or user action
        const isQuestion = resourceId.startsWith('ask_');
        const isApproval = resourceId.startsWith('req_');
        const isAdminAction = !isQuestion && !isApproval;

        // System actions (automated by Lassare)
        if (!email && !userId) {
          return <span style={{ color: '#999' }}>-</span>;
        }
        if (email === 'system' || userId === 'system' || email?.includes('system@')) {
          return <Tag color="blue">Lassare System</Tag>;
        }

        // Format Slack identifiers for display
        const formatSlackId = (e: string) => {
          if (e.startsWith('slack_user:') || e.startsWith('slack_channel:')) {
            return e.split(':')[1] || e;
          }
          return e;
        };

        // Obfuscate email for privacy (e.g., m***@stooj.co)
        const obfuscateEmail = (e: string) => {
          if (!e || e.length === 0) return '-';
          if (e.startsWith('slack_user:') || e.startsWith('slack_channel:')) {
            return e.split(':')[1] || e;
          }
          if (!e.includes('@')) return e;
          const [local, domain] = e.split('@');
          if (!local || local.length === 0) return e;
          if (!domain || domain.length === 0) return e;
          return `${local[0]}***@${domain}`;
        };

        if (email) {
          if (isAdminAction) {
            // Admin actions: show clear email
            const displayEmail = formatSlackId(email);
            return (
              <Typography.Text
                copyable={{ text: email, tooltips: ['Copy Email', 'Copied!'] }}
                style={{ fontSize: 12 }}
              >
                {displayEmail}
              </Typography.Text>
            );
          } else {
            // User actions (MCP/Gateway): show obfuscated email
            return <span style={{ fontSize: 12 }}>{obfuscateEmail(email)}</span>;
          }
        }

        // Fallback to userId if no email
        if (userId) {
          return (
            <Typography.Text
              copyable={{ text: userId, tooltips: ['Copy User ID', 'Copied!'] }}
              style={{ fontSize: 12, fontFamily: 'monospace', color: '#999' }}
            >
              {userId.length > 18 ? `${userId.substring(0, 18)}...` : userId}
            </Typography.Text>
          );
        }

        return <span style={{ color: '#999' }}>-</span>;
      },
    },
    {
      title: 'Project',
      key: 'project',
      width: 160,
      ellipsis: true,
      render: (_, record: ActivityLogEntry) => {
        // Don't show project for MCP requests (questions/approves don't have real projects)
        const resourceId = record.resource_id || '';
        if (resourceId.startsWith('ask_') || resourceId.startsWith('aprv_')) {
          return <span style={{ color: '#999' }}>-</span>;
        }
        const projectId = record.metadata?.project_id;
        const projectName = record.metadata?.project_name;
        // Skip if no project_id, or if it's not a real project (only proj_ prefix is valid)
        if (!projectId || !projectId.startsWith('proj_')) {
          return <span style={{ color: '#999' }}>-</span>;
        }
        return (
          <div>
            {projectName && (
              <div style={{ fontSize: 12 }}>{projectName}</div>
            )}
            <Typography.Text
              copyable={{ text: projectId, tooltips: ['Copy', 'Copied!'] }}
              style={{ fontSize: 11, color: '#999' }}
            >
              {projectId.length > 16 ? `${projectId.slice(0, 16)}...` : projectId}
            </Typography.Text>
          </div>
        );
      },
    },
    {
      title: 'Description',
      key: 'description',
      ellipsis: true,
      render: (_, record: ActivityLogEntry) => {
        const resourceId = record.resource_id || '';
        const reason = record.metadata?.reason;
        const decision = record.metadata?.decision;
        const channel = record.metadata?.channel;
        const action = record.action;

        // Infer description from request ID prefix
        const isQuestion = resourceId.startsWith('ask_');
        const isApproval = resourceId.startsWith('req_');

        let description = '';

        if (isQuestion) {
          // MCP question descriptions
          if (action === 'created') {
            description = 'Question sent to Slack';
          } else if (action === 'approved' || action === 'answered' || action === 'decision') {
            description = 'Question answered';
          } else if (action === 'rejected' || action === 'denied') {
            description = 'Question declined';
          } else if (action === 'expired') {
            description = 'Question expired (no answer)';
          } else {
            description = `Question ${action.replace(/_/g, ' ')}`;
          }
        } else if (isApproval) {
          // Gateway approval descriptions
          if (action === 'created') {
            description = 'Approval request created';
          } else if (action === 'approved') {
            description = 'Request approved';
          } else if (action === 'rejected' || action === 'denied') {
            description = 'Request denied';
          } else if (action === 'expired') {
            description = 'Request expired (no decision)';
          } else if (action === 'escalated') {
            description = 'Request escalated';
          } else {
            description = `Request ${action.replace(/_/g, ' ')}`;
          }
        } else if (record.metadata?.source === 'portal') {
          // Portal customer events - use backend description
          description = record.metadata?.description || formatAction(action);
        } else {
          // Admin actions - show details from before/after
          description = formatAction(action);
          const before = record.metadata?.before;
          const after = record.metadata?.after;
          if (before && after) {
            const changes: string[] = [];
            for (const key of Object.keys(after)) {
              const bVal = before[key];
              const aVal = after[key];
              if (bVal !== aVal && aVal !== undefined) {
                const label = key.replace(/_/g, ' ');
                changes.push(`${label}: ${bVal ?? 'none'} → ${aVal}`);
              }
            }
            if (changes.length > 0) {
              description += ` (${changes.join(', ')})`;
            }
          }
        }

        if (decision) description += `: ${decision}`;
        if (channel) description += ` via ${channel}`;
        if (reason) description += ` - ${reason}`;

        return <span style={{ fontSize: '12px' }}>{description}</span>;
      },
    },
  ];

  console.log('[CompanyDetails] About to render JSX');

  return (
    <div style={{ padding: '24px' }}>
      {/* Header with back button */}
      <div style={{ marginBottom: '24px' }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => router.back()}>
          Back to Companies
        </Button>
      </div>

      {/* Pending Closure Banner */}
      {company?.status === 'pending_closure' && (
        <Alert
          type="error"
          showIcon
          icon={<DeleteOutlined />}
          message={
            <Space>
              <span style={{ fontWeight: 600 }}>Account Pending Closure</span>
              <Tag color="red">
                <ClockCircleOutlined /> {company.days_until_deletion ?? 0} days until deletion
              </Tag>
            </Space>
          }
          description={
            <div style={{ marginTop: 8 }}>
              <Space direction="vertical" size={4}>
                <span>
                  <CalendarOutlined style={{ marginRight: 4 }} />
                  Permanent deletion scheduled: {company.closure_effective_at
                    ? new Date(company.closure_effective_at).toLocaleDateString('en-US', {
                        year: 'numeric',
                        month: 'long',
                        day: 'numeric',
                      })
                    : 'Unknown'}
                </span>
                {company.closure_requested_at && (
                  <span style={{ color: '#999' }}>
                    Requested: {new Date(company.closure_requested_at).toLocaleString()}
                  </span>
                )}
              </Space>
              <div style={{ marginTop: 12 }}>
                <Space>
                  <Button
                    type="primary"
                    icon={<CheckCircleOutlined />}
                    onClick={() => {
                      setCancelClosureReason('');
                      setCancelClosureModalVisible(true);
                    }}
                  >
                    Cancel Closure
                  </Button>
                  <Button
                    icon={<CalendarOutlined />}
                    onClick={() => {
                      modal.confirm({
                        title: 'Extend Grace Period',
                        icon: <ExclamationCircleOutlined />,
                        content: (
                          <div>
                            <p>Extend the deletion date for this account. Maximum 90 days from original request.</p>
                            <p style={{ color: '#999', fontSize: 12 }}>
                              Original request: {company.closure_requested_at ? new Date(company.closure_requested_at).toLocaleDateString() : 'Unknown'}
                            </p>
                          </div>
                        ),
                        okText: 'Extend by 14 Days',
                        onOk: async () => {
                          try {
                            const newDate = new Date();
                            newDate.setDate(newDate.getDate() + 14 + (company.days_until_deletion || 0));
                            await adminApi.post(`/admin/companies/${companyId}/extend-closure`, {
                              newEffectiveDate: newDate.toISOString(),
                              reason: 'Extended by admin via company details page',
                            });
                            message.success('Grace period extended');
                            fetchCompany();
                          } catch (err: any) {
                            message.error(err.response?.data?.detail || 'Failed to extend grace period');
                          }
                        },
                      });
                    }}
                  >
                    Extend Grace Period
                  </Button>
                  <Popconfirm
                    title="Expedite Deletion (GDPR)"
                    description={
                      <div style={{ maxWidth: 400 }}>
                        <p style={{ color: '#ff4d4f', fontWeight: 600 }}>
                          This will IMMEDIATELY and PERMANENTLY delete all company data.
                        </p>
                        <p>Only use this for verified GDPR erasure requests.</p>
                      </div>
                    }
                    onConfirm={async () => {
                      try {
                        await adminApi.post(`/admin/companies/${companyId}/expedite-deletion`, {
                          gdprAcknowledgment: true,
                          reason: 'GDPR erasure request processed by admin',
                        });
                        message.success('Company permanently deleted');
                        router.push('/admin/companies');
                      } catch (err: any) {
                        message.error(err.response?.data?.detail || 'Failed to expedite deletion');
                      }
                    }}
                    okText="Delete Now"
                    okButtonProps={{ danger: true }}
                    cancelText="Cancel"
                  >
                    <Button danger icon={<DeleteOutlined />}>
                      Expedite Deletion (GDPR)
                    </Button>
                  </Popconfirm>
                </Space>
              </div>
            </div>
          }
          style={{ marginBottom: 24 }}
        />
      )}

      {/* Tabs for Overview and Activity Log */}
      <Tabs activeKey={activeTab} onChange={setActiveTab}>
        <TabPane tab="Overview" key="overview">
          {/* Company Information Card */}
          <Card title="Company Information" style={{ marginBottom: '16px' }}>
        <Descriptions bordered column={2}>
          <Descriptions.Item label="Company Name"><strong>{company.company_name}</strong></Descriptions.Item>
          <Descriptions.Item label="Company ID">
            <Typography.Text copyable={{ tooltips: ['Copy', 'Copied!'] }}>
              {company.company_id}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="Owner Email">{company.owner_email}</Descriptions.Item>
          <Descriptions.Item label="Status">
            <Tag color={company.status === 'active' ? 'green' : 'red'}>
              {company.status.toUpperCase()}
            </Tag>
          </Descriptions.Item>
          <Descriptions.Item label="Created At">
            {dayjs(company.created_at).format('MMM D, YYYY HH:mm')} UTC
          </Descriptions.Item>
        </Descriptions>
      </Card>

      {/* Usage Card */}
      <Card title="Usage" style={{ marginBottom: '16px' }}>
        <Statistic
          title={`Today's Requests (${company.timezone})`}
          value={company.current_day_count}
        />
      </Card>

      {/* Resource Counts Card */}
      <Card title="Resources" style={{ marginBottom: '16px' }}>
        <Row gutter={16}>
          <Col span={6}>
            <Statistic title="Users" value={company.total_users} />
          </Col>
          <Col span={6}>
            <Statistic title="Projects" value={company.total_projects} />
          </Col>
          <Col span={6}>
            <Statistic title="Webhooks" value={company.total_webhooks} />
          </Col>
          <Col span={6}>
            <Statistic title="API Keys" value={company.total_api_keys} />
          </Col>
        </Row>
      </Card>

      {/* Integrations Card - for debugging and engagement insights */}
      <Card title="Integrations" style={{ marginBottom: '16px' }}>
        <Row gutter={16}>
          <Col span={4}>
            <Statistic
              title="Slack"
              value={company.slack_connected ? 'Connected' : 'No'}
              valueStyle={{ color: company.slack_connected ? '#3f8600' : '#999', fontSize: 14 }}
            />
            {company.slack_workspace_id && (
              <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                {company.slack_workspace_id}
              </Typography.Text>
            )}
          </Col>
          <Col span={4}>
            <Statistic
              title="Teams"
              value={company.teams_connected ? 'Connected' : 'No'}
              valueStyle={{ color: company.teams_connected ? '#3f8600' : '#999', fontSize: 14 }}
            />
            {company.teams_tenant_id && (
              <Typography.Text type="secondary" style={{ fontSize: 10 }}>
                {company.teams_tenant_id}
              </Typography.Text>
            )}
          </Col>
          <Col span={5}>
            <Statistic
              title="Approvers"
              value={company.approvers_active || 0}
              suffix={`/ ${company.approvers_total || 0}`}
            />
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              {company.channel_stats?.email || 0} email, {company.channel_stats?.slack_user || 0} slack, {company.channel_stats?.system || 0} webhook
            </Typography.Text>
          </Col>
          <Col span={5}>
            <Statistic
              title="API Keys"
              value={company.api_keys_active || 0}
              suffix="active"
            />
            {company.api_keys_last_used && (
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                Last: {dayjs(company.api_keys_last_used).format('MMM D, HH:mm')} UTC
              </Typography.Text>
            )}
          </Col>
          <Col span={6}>
            <div style={{ marginBottom: 8 }}>
              <Typography.Text type="secondary">Custom Sending Domain</Typography.Text>
            </div>
            {company.custom_sending_domain ? (
              <Tag
                color="green"
                title="Lassare sends emails from this domain"
                style={{ fontSize: 11 }}
              >
                {company.custom_sending_domain}
              </Tag>
            ) : (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>Not configured</Typography.Text>
            )}
          </Col>
        </Row>
      </Card>

      {/* Health Status Card */}
      <Card
        title="Health Status"
        style={{ marginBottom: '16px' }}
        extra={
          hasHealthIssues ? (
            <Tag color="warning" icon={<WarningOutlined />}>Issues Detected</Tag>
          ) : (
            <Tag color="success" icon={<CheckCircleOutlined />}>Healthy</Tag>
          )
        }
      >
        <Row gutter={16} style={{ marginBottom: '16px' }}>
          <Col span={8}>
            <Statistic
              title="DLQ Entries"
              value={company.dlq_entries}
              valueStyle={{ color: company.dlq_entries > 0 ? '#cf1322' : '#3f8600' }}
            />
          </Col>
          <Col span={8}>
            <Statistic
              title="Circuit Breakers Open"
              value={company.circuit_breakers_open.length}
              valueStyle={{ color: company.circuit_breakers_open.length > 0 ? '#cf1322' : '#3f8600' }}
            />
          </Col>
          <Col span={8}>
            <Statistic
              title="Recent Errors"
              value={company.recent_errors.length}
              valueStyle={{ color: company.recent_errors.length > 0 ? '#cf1322' : '#3f8600' }}
            />
          </Col>
        </Row>

        {company.recent_errors.length > 0 && (
          <div>
            <h4>Recent Errors</h4>
            <Table
              dataSource={company.recent_errors}
              columns={errorColumns}
              pagination={false}
              size="small"
              rowKey={(record) => record.timestamp}
            />
          </div>
        )}

        {company.circuit_breakers_open.length > 0 && (
          <div style={{ marginTop: '16px' }}>
            <h4>
              <ThunderboltOutlined style={{ color: '#cf1322', marginRight: '8px' }} />
              Open Circuit Breakers
            </h4>
            <List
              size="small"
              bordered
              dataSource={company.circuit_breakers_open}
              renderItem={(webhookId: string) => (
                <List.Item
                  actions={[
                    <Popconfirm
                      key="reset"
                      title="Reset Circuit Breaker"
                      description="This will allow webhook deliveries to resume. Make sure the endpoint is fixed."
                      onConfirm={() => handleResetCircuitBreaker(webhookId)}
                      okText="Reset"
                      cancelText="Cancel"
                    >
                      <Button
                        type="primary"
                        size="small"
                        danger
                        icon={<ReloadOutlined />}
                        loading={resettingCircuitBreaker === webhookId}
                      >
                        Reset
                      </Button>
                    </Popconfirm>,
                  ]}
                >
                  <List.Item.Meta
                    title={<code style={{ fontSize: '12px' }}>{webhookId}</code>}
                    description="Circuit breaker is open - deliveries paused"
                  />
                </List.Item>
              )}
            />
          </div>
        )}
      </Card>

      {/* Admin Actions Card */}
      <Card title="Admin Actions" style={{ marginBottom: '16px' }}>
        <Space wrap>
          <SuspendButton
            companyId={company.company_id}
            companyName={company.company_name}
            currentStatus={company.status}
            onSuccess={fetchCompany}
          />
          {/* Initiate Closure - only show if not already pending closure */}
          {company.status !== 'pending_closure' && (
            <Popconfirm
              title="Initiate Account Closure"
              description={
                <div style={{ maxWidth: 350 }}>
                  <p>This will schedule the account for deletion in 30 days.</p>
                  <p>Use this for:</p>
                  <ul style={{ paddingLeft: 16, margin: '8px 0' }}>
                    <li>Customer requests via support</li>
                    <li>ToS violations</li>
                    <li>Test account cleanup</li>
                  </ul>
                  <p style={{ color: '#999', fontSize: 12 }}>
                    You can cancel or extend the grace period later.
                  </p>
                </div>
              }
              onConfirm={async () => {
                try {
                  await adminApi.post(`/admin/companies/${company.company_id}/initiate-closure`, {
                    reason: 'Initiated by admin via company details page',
                    gracePeriodDays: 30,
                  });
                  message.success('Account closure initiated (30 day grace period)');
                  fetchCompany();
                } catch (err: any) {
                  message.error(err.response?.data?.detail || 'Failed to initiate closure');
                }
              }}
              okText="Initiate Closure"
              okButtonProps={{ danger: true }}
              cancelText="Cancel"
            >
              <Button danger icon={<DeleteOutlined />}>
                Initiate Closure
              </Button>
            </Popconfirm>
          )}
          <Button icon={<ReloadOutlined />} onClick={fetchCompany}>
            Refresh
          </Button>
        </Space>
      </Card>
        </TabPane>

        <TabPane tab={<span><HistoryOutlined />Activity Log</span>} key="activity">
          {/* Activity Log Filters */}
          <Card style={{ marginBottom: '16px' }}>
            <Space size="middle" wrap>
              <RangePicker
                value={dateRange}
                onChange={(dates) => setDateRange(dates as [dayjs.Dayjs | null, dayjs.Dayjs | null])}
                format="YYYY-MM-DD"
                placeholder={['Start Date', 'End Date']}
              />
              <Select
                placeholder="Filter by action type"
                value={eventTypeFilter}
                onChange={setEventTypeFilter}
                style={{ width: 220 }}
                allowClear
              >
                <Option value="" disabled style={{ fontWeight: 'bold' }}>Gateway Events</Option>
                <Option value="created">Request Created</Option>
                <Option value="decision">Decision Made</Option>
                <Option value="notification_sent">Notification Sent</Option>
                <Option value="reminder_sent">Reminder Sent</Option>
                <Option value="expired">Request Expired</Option>
                <Option value="escalated">Request Escalated</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Admin Actions</Option>
                <Option value="company_suspend">Company Suspend</Option>
                <Option value="company_unsuspend">Company Unsuspend</Option>
                <Option value="closure_initiated_by_admin">Closure Initiated (Admin)</Option>
                <Option value="closure_cancelled_by_admin">Closure Cancelled (Admin)</Option>
                <Option value="circuit_breaker_reset">Circuit Breaker Reset</Option>
                <Option value="dlq_retry">DLQ Retry</Option>
                <Option value="dlq_purge">DLQ Purge</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Auth</Option>
                <Option value="login">Login</Option>
                <Option value="logout">Logout</Option>
                <Option value="password_changed">Password Changed</Option>
                <Option value="email_verified">Email Verified</Option>
                <Option value="mfa_enabled">MFA Enabled</Option>
                <Option value="mfa_disabled">MFA Disabled</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Team</Option>
                <Option value="team_invitation_sent">Invitation Sent</Option>
                <Option value="team_invitation_cancelled">Invitation Cancelled</Option>
                <Option value="team_member_joined">Member Joined</Option>
                <Option value="team_member_removed">Member Removed</Option>
                <Option value="team_role_changed">Role Changed</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Projects</Option>
                <Option value="project_created">Project Created</Option>
                <Option value="project_updated">Project Updated</Option>
                <Option value="project_deleted">Project Deleted</Option>
                <Option value="project_promoted">Project Promoted</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: API Keys</Option>
                <Option value="api_key_created">API Key Created</Option>
                <Option value="api_key_revoked">API Key Revoked</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Webhooks</Option>
                <Option value="webhook_created">Webhook Created</Option>
                <Option value="webhook_updated">Webhook Updated</Option>
                <Option value="webhook_deleted">Webhook Deleted</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Approvers</Option>
                <Option value="approver_created">Approver Created</Option>
                <Option value="approver_updated">Approver Updated</Option>
                <Option value="approver_verification_sent">Verification Sent</Option>
                <Option value="approver_verified">Approver Verified</Option>
                <Option value="approver_verification_revoked">Verification Revoked</Option>
                <Option value="approver_removed">Approver Removed</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Policies</Option>
                <Option value="policy_created">Policy Created</Option>
                <Option value="policy_updated">Policy Updated</Option>
                <Option value="policy_deleted">Policy Deleted</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Integrations</Option>
                <Option value="slack_connected">Slack Connected</Option>
                <Option value="slack_disconnected">Slack Disconnected</Option>
                <Option value="teams_connected">Teams Connected</Option>
                <Option value="teams_disconnected">Teams Disconnected</Option>
                <Option value="" disabled style={{ fontWeight: 'bold', marginTop: '8px' }}>Portal: Account</Option>
                <Option value="account_closure_initiated">Closure Initiated (User)</Option>
                <Option value="account_closure_cancelled">Closure Cancelled (User)</Option>
                <Option value="company_updated">Company Updated</Option>
                <Option value="settings_updated">Settings Updated</Option>
              </Select>
              <Select
                placeholder="Filter by project"
                value={projectFilter}
                onChange={setProjectFilter}
                style={{ width: 180 }}
                allowClear
                showSearch
                optionFilterProp="children"
                suffixIcon={<ProjectOutlined />}
              >
                {projects.map(project => (
                  <Option key={project.project_id} value={project.project_id}>
                    {project.project_name}
                  </Option>
                ))}
              </Select>
              <Button icon={<ReloadOutlined />} onClick={fetchActivityLogs}>
                Refresh
              </Button>
              <Button
                icon={<DownloadOutlined />}
                onClick={handleExportCSV}
                disabled={!activityLogs || activityLogs.entries.length === 0}
              >
                Export CSV
              </Button>
            </Space>
          </Card>

          {/* Activity Log Table */}
          <Card>
            {activityError && (
              <Alert
                type="error"
                message="Failed to Load Activity Logs"
                description={activityError}
                showIcon
                style={{ marginBottom: '16px' }}
              />
            )}
            <Table
              columns={activityColumns}
              dataSource={activityLogs?.entries || []}
              rowKey={(record) => `${record.timestamp}-${record.event_type}-${record.resource_id}`}
              loading={activityLoading}
              pagination={{
                defaultPageSize: 50,
                pageSizeOptions: ['25', '50', '100', '200'],
                showSizeChanger: true,
                showTotal: (total) => `Total: ${total} events`,
              }}
              locale={{
                emptyText: activityError ? (
                  <Empty description="Failed to load activity logs" />
                ) : (
                  <Empty description="No activity logs found for this company" />
                ),
              }}
            />
            {activityLogs && (
              <div style={{ marginTop: '16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ color: '#999', fontSize: '12px' }}>
                  Showing {activityLogs.entries.length} events
                  {activityLogs.start_date && activityLogs.end_date && (
                    <span>
                      {' '}
                      from {new Date(activityLogs.start_date).toLocaleDateString()} to{' '}
                      {new Date(activityLogs.end_date).toLocaleDateString()}
                    </span>
                  )}
                </span>
                {activityLogs.next_token && (
                  <Button
                    onClick={() => fetchActivityLogs(true)}
                    loading={activityLoading}
                    size="small"
                  >
                    Load More
                  </Button>
                )}
              </div>
            )}
          </Card>
        </TabPane>

        {/* Users Tab */}
        <TabPane tab={<span><TeamOutlined /> Users</span>} key="users">
          <Card
            title={`Users (${users.length})`}
            extra={
              <Button icon={<ReloadOutlined />} onClick={fetchUsers} loading={usersLoading}>
                Refresh
              </Button>
            }
          >
            <Table
              dataSource={users}
              rowKey="userId"
              loading={usersLoading}
              pagination={{ pageSize: 20 }}
              columns={[
                {
                  title: 'User',
                  key: 'user',
                  width: 280,
                  render: (_, record: CompanyUser) => {
                    const isPending = record.status === 'pending';
                    // Show full email for owner, obfuscate for others
                    const obfuscateEmail = (e: string) => {
                      const [local, domain] = e.split('@');
                      if (!domain) return e;
                      return `${local[0]}***@${domain}`;
                    };
                    const displayEmail = record.isOwner
                      ? record.email
                      : obfuscateEmail(record.email);
                    return (
                      <Space>
                        <UserOutlined />
                        <div>
                          <div style={{ fontWeight: record.isOwner ? 600 : 400 }}>
                            {record.displayName || displayEmail}
                            {record.isOwner && (
                              <Tag color="gold" icon={<CrownOutlined />} style={{ marginLeft: 8 }}>
                                Owner
                              </Tag>
                            )}
                          </div>
                          {/* Only show user ID for registered users (not pending invitations) */}
                          {!isPending && record.userId && record.userId.startsWith('user_') ? (
                            <Typography.Text
                              copyable={{ text: record.userId, tooltips: ['Copy User ID', 'Copied!'] }}
                              style={{ fontSize: 11, color: '#999', fontFamily: 'monospace' }}
                            >
                              {record.userId.length > 20 ? `${record.userId.substring(0, 20)}...` : record.userId}
                            </Typography.Text>
                          ) : isPending ? (
                            <Typography.Text style={{ fontSize: 11, color: '#999', fontStyle: 'italic' }}>
                              Invitation pending
                            </Typography.Text>
                          ) : null}
                        </div>
                      </Space>
                    );
                  },
                },
                {
                  title: 'Role',
                  dataIndex: 'role',
                  key: 'role',
                  width: 120,
                  render: (role: string) => (
                    <Tag color={role === 'admin' ? 'blue' : role === 'developer' ? 'green' : 'default'}>
                      {role.toUpperCase()}
                    </Tag>
                  ),
                },
                {
                  title: 'Status',
                  dataIndex: 'status',
                  key: 'status',
                  width: 100,
                  render: (status: string) => {
                    let color = 'green';
                    let label = status.toUpperCase();
                    if (status === 'pending') {
                      color = 'orange';
                      label = 'INVITED';
                    } else if (status === 'disabled') {
                      color = 'red';
                    } else if (status !== 'active') {
                      color = 'default';
                    }
                    return <Tag color={color}>{label}</Tag>;
                  },
                },
                {
                  title: 'Created',
                  dataIndex: 'createdAt',
                  key: 'createdAt',
                  width: 160,
                  render: (date: string) => date ? `${dayjs(date).format('MMM D, YYYY')} UTC` : '-',
                },
                {
                  title: 'Last Login',
                  dataIndex: 'lastLoginAt',
                  key: 'lastLoginAt',
                  width: 180,
                  render: (date: string) => date ? `${dayjs(date).format('MMM D, YYYY HH:mm')} UTC` : 'Never',
                },
                {
                  title: 'Actions',
                  key: 'actions',
                  width: 200,
                  render: (_, record: CompanyUser) => (
                    <Space size="small">
                      {/* Hide Reset Password for pending invitations (no account exists yet) */}
                      {record.status !== 'pending' && (
                        <Popconfirm
                          title="Force Password Reset"
                          description="This will send a password reset email to the user."
                          onConfirm={async () => {
                            try {
                              await adminApi.post(`/admin/users/${record.userId}/force-password-reset`);
                              message.success('Password reset email sent');
                            } catch (err: any) {
                              message.error(err.response?.data?.detail || 'Failed to send reset email');
                            }
                          }}
                          okText="Send Reset"
                          cancelText="Cancel"
                        >
                          <Button size="small" icon={<LockOutlined />}>
                            Reset Password
                          </Button>
                        </Popconfirm>
                      )}
                      {/* Hide for owners and pending invitations (invited users don't have real accounts yet) */}
                      {!record.isOwner && record.status !== 'pending' && (
                        <Popconfirm
                          title={record.status === 'active' ? 'Disable User' : 'Enable User'}
                          description={
                            record.status === 'active'
                              ? 'This will prevent the user from logging in.'
                              : 'This will allow the user to log in again.'
                          }
                          onConfirm={async () => {
                            try {
                              await adminApi.put(`/admin/users/${record.userId}/disable`, {
                                disabled: record.status === 'active',
                                reason: `${record.status === 'active' ? 'Disabled' : 'Enabled'} by admin via company details page`,
                              });
                              message.success(`User ${record.status === 'active' ? 'disabled' : 'enabled'}`);
                              fetchUsers();
                            } catch (err: any) {
                              message.error(err.response?.data?.detail || 'Failed to update user status');
                            }
                          }}
                          okText={record.status === 'active' ? 'Disable' : 'Enable'}
                          okButtonProps={{ danger: record.status === 'active' }}
                          cancelText="Cancel"
                        >
                          <Button
                            size="small"
                            danger={record.status === 'active'}
                            icon={record.status === 'active' ? <StopOutlined /> : <CheckCircleOutlined />}
                          >
                            {record.status === 'active' ? 'Disable' : 'Enable'}
                          </Button>
                        </Popconfirm>
                      )}
                    </Space>
                  ),
                },
              ]}
            />

            {/* Transfer Ownership Section */}
            <Card title="Transfer Ownership" style={{ marginTop: 16 }} size="small">
              <Alert
                type="warning"
                showIcon
                icon={<SwapOutlined />}
                message="Transfer company ownership to another user"
                description="The current owner will be demoted to admin. This action requires superadmin privileges."
                style={{ marginBottom: 16 }}
              />
              <Space>
                <Select
                  style={{ width: 300 }}
                  placeholder="Select new owner"
                  showSearch
                  optionFilterProp="children"
                  options={users
                    .filter(u => !u.isOwner && u.status === 'active')
                    .map(u => ({ value: u.userId, label: `${u.displayName || u.email} (${u.role})` }))}
                  onChange={(userId) => {
                    modal.confirm({
                      title: 'Transfer Ownership',
                      icon: <ExclamationCircleOutlined />,
                      content: (
                        <div>
                          <p>Are you sure you want to transfer ownership to this user?</p>
                          <p style={{ color: '#ff4d4f' }}>
                            The current owner will be demoted to admin role.
                          </p>
                        </div>
                      ),
                      okText: 'Transfer',
                      okButtonProps: { danger: true },
                      onOk: async () => {
                        try {
                          await adminApi.put(`/admin/companies/${companyId}/transfer-ownership`, {
                            newOwnerUserId: userId,
                            reason: 'Transferred by admin via company details page',
                          });
                          message.success('Ownership transferred successfully');
                          fetchCompany();
                          fetchUsers();
                        } catch (err: any) {
                          message.error(err.response?.data?.detail || 'Failed to transfer ownership');
                        }
                      },
                    });
                  }}
                />
              </Space>
            </Card>

          </Card>
        </TabPane>

        <TabPane tab={<span><FileTextOutlined /> Notes</span>} key="notes">
          <Card
            title={<><FileTextOutlined /> Admin Notes</>}
            extra={
              <Button
                size="small"
                onClick={() => setAdminNotesModalVisible(true)}
              >
                {company?.adminNotes ? 'Edit' : 'Add Notes'}
              </Button>
            }
          >
            {company?.adminNotes ? (
              <Typography.Paragraph
                style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}
              >
                {company.adminNotes}
              </Typography.Paragraph>
            ) : (
              <Typography.Text type="secondary">
                No admin notes. Add notes about special arrangements, support history, etc.
              </Typography.Text>
            )}
          </Card>
        </TabPane>
      </Tabs>

      {/* Admin Notes Modal */}
      <Modal
        title="Admin Notes"
        open={adminNotesModalVisible}
        onCancel={() => setAdminNotesModalVisible(false)}
        footer={null}
        width={600}
      >
        <Form
          layout="vertical"
          initialValues={{ notes: company?.adminNotes || '' }}
          onFinish={async (values) => {
            try {
              await adminApi.put(`/admin/companies/${company.company_id}/notes`, {
                notes: values.notes || null,
              });
              message.success('Admin notes updated');
              setAdminNotesModalVisible(false);
              fetchCompany();
            } catch (err: any) {
              message.error(err.response?.data?.detail || 'Failed to update notes');
            }
          }}
        >
          <Form.Item
            name="notes"
            label="Notes"
            extra={<span style={{ display: 'block', marginTop: 24 }}>Internal notes visible only to admins. Use for special arrangements, support history, etc.</span>}
          >
            <Input.TextArea
              rows={6}
              placeholder="Enter admin notes..."
              maxLength={5000}
              showCount
            />
          </Form.Item>
          <Form.Item style={{ marginBottom: 0, textAlign: 'right' }}>
            <Space>
              <Button onClick={() => setAdminNotesModalVisible(false)}>Cancel</Button>
              <Button type="primary" htmlType="submit">Save Notes</Button>
            </Space>
          </Form.Item>
        </Form>
      </Modal>

      {/* Cancel Closure Modal */}
      <Modal
        title="Cancel Account Closure"
        open={cancelClosureModalVisible}
        onCancel={() => setCancelClosureModalVisible(false)}
        onOk={async () => {
          if (!cancelClosureReason.trim()) {
            message.error('Please enter a reason for cancelling the closure');
            return;
          }
          try {
            await adminApi.post(`/admin/companies/${companyId}/cancel-closure`, {
              reason: cancelClosureReason.trim(),
            });
            message.success('Account closure cancelled');
            setCancelClosureModalVisible(false);
            setCancelClosureReason('');
            fetchCompany();
          } catch (err: any) {
            message.error(err.response?.data?.detail || 'Failed to cancel closure');
          }
        }}
        okText="Cancel Closure"
        cancelText="Keep Pending"
      >
        <p style={{ marginBottom: 16 }}>This will restore the account to active status.</p>
        <div style={{ marginBottom: 8 }}>
          <span style={{ color: '#ff4d4f', marginRight: 4 }}>*</span>
          Reason for cancellation
        </div>
        <div style={{ marginBottom: 24 }}>
          <Input.TextArea
            rows={3}
            placeholder="Why are you cancelling this closure request?"
            value={cancelClosureReason}
            onChange={(e) => setCancelClosureReason(e.target.value)}
            maxLength={500}
            showCount
          />
        </div>
      </Modal>
    </div>
  );
}
