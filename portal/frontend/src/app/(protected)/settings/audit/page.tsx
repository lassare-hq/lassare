'use client';

/**
 * Audit Log Page
 *
 * Displays company activity log with:
 * - Last 30 days of user activity
 * - Filter by action type
 * - Export to CSV
 * - Pagination (50 entries per page)
 */

import React, { useEffect, useState, useCallback } from 'react';
import {
  Card,
  Table,
  Space,
  Typography,
  Select,
  DatePicker,
  Button,
  Tag,
  Spin,
  Empty,
  message,
  Modal,
  Tooltip,
  Descriptions,
  Alert,
} from 'antd';
import {
  SafetyOutlined,
  DownloadOutlined,
  FilterOutlined,
  ReloadOutlined,
  LoginOutlined,
  LogoutOutlined,
  SettingOutlined,
  TeamOutlined,
  KeyOutlined,
  LockOutlined,
  ProjectOutlined,
  ApiOutlined,
  CheckCircleOutlined,
  RiseOutlined,
  FileProtectOutlined,
  ContactsOutlined,
  UserAddOutlined,
  EyeOutlined,
  InfoCircleOutlined,
  MailOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import api from '@/services/api-client';
import dayjs from 'dayjs';
import { useTimezone } from '@/hooks/useTimezone';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import type { EnvironmentId } from '@/types/approver';

const { Title, Text } = Typography;
const { RangePicker } = DatePicker;
const { Option } = Select;

interface AuditLogEntry {
  id: string;
  timestamp: string;
  activityType: string;
  userId: string;
  userEmail: string;
  description: string;
  details: Record<string, any>;
  ipAddress: string | null;
}

interface AuditLogResponse {
  entries: AuditLogEntry[];
  limit: number;
  nextToken: string | null;
}

// Portal events only - Gateway approval workflow events are shown in Requests page
const activityTypeOptions = [
  // Auth events
  { value: 'login', label: 'Login', icon: <LoginOutlined /> },
  { value: 'logout', label: 'Logout', icon: <LogoutOutlined /> },
  { value: 'password_changed', label: 'Password Changed', icon: <LockOutlined /> },
  { value: 'email_verified', label: 'Email Verified', icon: <CheckCircleOutlined /> },
  { value: 'mfa_enabled', label: 'MFA Enabled', icon: <LockOutlined /> },
  { value: 'mfa_disabled', label: 'MFA Disabled', icon: <LockOutlined /> },
  // Team events
  { value: 'team_invitation_sent', label: 'Invitation Sent', icon: <TeamOutlined /> },
  { value: 'team_invitation_cancelled', label: 'Invitation Cancelled', icon: <TeamOutlined /> },
  { value: 'team_member_joined', label: 'Member Joined', icon: <TeamOutlined /> },
  { value: 'team_member_removed', label: 'Member Removed', icon: <TeamOutlined /> },
  { value: 'team_role_changed', label: 'Role Changed', icon: <TeamOutlined /> },
  // Project events
  { value: 'project_created', label: 'Project Created', icon: <ProjectOutlined /> },
  { value: 'project_updated', label: 'Project Updated', icon: <ProjectOutlined /> },
  { value: 'project_deleted', label: 'Project Deleted', icon: <ProjectOutlined /> },
  { value: 'project_promoted', label: 'Project Promoted', icon: <RiseOutlined /> },
  { value: 'channel_config_updated', label: 'Channel Config Updated', icon: <ProjectOutlined /> },
  // Webhook events
  { value: 'webhook_created', label: 'Webhook Created', icon: <ApiOutlined /> },
  { value: 'webhook_updated', label: 'Webhook Updated', icon: <ApiOutlined /> },
  { value: 'webhook_deleted', label: 'Webhook Deleted', icon: <ApiOutlined /> },
  { value: 'circuit_breaker_reset', label: 'Circuit Breaker Reset', icon: <ApiOutlined /> },
  // API Key events
  { value: 'api_key_created', label: 'API Key Created', icon: <KeyOutlined /> },
  { value: 'api_key_revoked', label: 'API Key Revoked', icon: <KeyOutlined /> },
  // Company events
  { value: 'company_updated', label: 'Company Updated', icon: <SettingOutlined /> },
  { value: 'slack_connected', label: 'Slack Connected', icon: <ApiOutlined /> },
  { value: 'slack_disconnected', label: 'Slack Disconnected', icon: <ApiOutlined /> },
  // Approver events
  { value: 'approver_created', label: 'Approver Created', icon: <UserAddOutlined /> },
  { value: 'approver_updated', label: 'Approver Updated', icon: <ContactsOutlined /> },
  { value: 'approver_verification_sent', label: 'Verification Sent', icon: <ContactsOutlined /> },
  { value: 'approver_verified', label: 'Approver Verified', icon: <CheckCircleOutlined /> },
  { value: 'approver_verification_revoked', label: 'Verification Revoked', icon: <ContactsOutlined /> },
  { value: 'approver_removed', label: 'Approver Removed', icon: <ContactsOutlined /> },
  // Policy events
  { value: 'policy_created', label: 'Policy Created', icon: <FileProtectOutlined /> },
  { value: 'policy_updated', label: 'Policy Updated', icon: <FileProtectOutlined /> },
  { value: 'policy_deleted', label: 'Policy Deleted', icon: <FileProtectOutlined /> },
  // Verified email events
  { value: 'verified_email_added', label: 'Verified Email Added', icon: <MailOutlined /> },
  { value: 'verified_email_removed', label: 'Verified Email Removed', icon: <MailOutlined /> },
  // Account closure events
  { value: 'account_closure_initiated', label: 'Closure Initiated', icon: <WarningOutlined /> },
  { value: 'account_closure_cancelled', label: 'Closure Cancelled', icon: <CheckCircleOutlined /> },
  // Teams integration events
  { value: 'teams_connected', label: 'Teams Connected', icon: <ApiOutlined /> },
  { value: 'teams_disconnected', label: 'Teams Disconnected', icon: <ApiOutlined /> },
  // Email domain events
  { value: 'email_domain_added', label: 'Email Domain Added', icon: <MailOutlined /> },
  { value: 'email_domain_verified', label: 'Email Domain Verified', icon: <MailOutlined /> },
  { value: 'email_domain_updated', label: 'Email Domain Updated', icon: <MailOutlined /> },
  { value: 'email_domain_default_set', label: 'Email Domain Set Default', icon: <MailOutlined /> },
  { value: 'email_domain_default_cleared', label: 'Email Domain Cleared', icon: <MailOutlined /> },
  { value: 'email_domain_removed', label: 'Email Domain Removed', icon: <MailOutlined /> },
  // Settings events
  { value: 'settings_updated', label: 'Settings Updated', icon: <SettingOutlined /> },
];

const getActivityTypeColor = (type: string): string => {
  const colors: Record<string, string> = {
    // Auth events
    login: 'green',
    logout: 'default',
    password_changed: 'blue',
    email_verified: 'green',
    mfa_enabled: 'green',
    mfa_disabled: 'orange',
    // Team events
    team_invitation_sent: 'orange',
    team_invitation_cancelled: 'volcano',
    team_member_joined: 'green',
    team_member_removed: 'volcano',
    team_role_changed: 'blue',
    // Project events
    project_created: 'cyan',
    project_updated: 'blue',
    project_deleted: 'volcano',
    project_promoted: 'green',
    channel_config_updated: 'blue',
    // Webhook events
    webhook_created: 'purple',
    webhook_updated: 'blue',
    webhook_deleted: 'volcano',
    circuit_breaker_reset: 'orange',
    // API Key events
    api_key_created: 'blue',
    api_key_revoked: 'volcano',
    // Company events
    company_updated: 'blue',
    slack_connected: 'green',
    slack_disconnected: 'orange',
    // Approver events
    approver_created: 'cyan',
    approver_updated: 'blue',
    approver_verification_sent: 'orange',
    approver_verified: 'green',
    approver_verification_revoked: 'volcano',
    approver_removed: 'volcano',
    // Policy events
    policy_created: 'cyan',
    policy_updated: 'blue',
    policy_deleted: 'volcano',
    // Verified email events
    verified_email_added: 'green',
    verified_email_removed: 'volcano',
    // Account closure events - account ending (red), recovery (green)
    account_closure_initiated: 'red',
    account_closure_cancelled: 'green',
    // Teams integration events
    teams_connected: 'green',
    teams_disconnected: 'orange',
    // Email domain events
    email_domain_added: 'cyan',
    email_domain_verified: 'green',
    email_domain_updated: 'blue',
    email_domain_default_set: 'green',
    email_domain_default_cleared: 'orange',
    email_domain_removed: 'volcano',
    // Settings events
    settings_updated: 'blue',
  };
  return colors[type] || 'default';
};

const getActivityTypeLabel = (type: string): string => {
  const option = activityTypeOptions.find(o => o.value === type);
  return option?.label || type.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
};

interface Project {
  projectId: string;
  projectName: string;
}

export default function AuditLogPage() {
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [entries, setEntries] = useState<AuditLogEntry[]>([]);
  const [nextToken, setNextToken] = useState<string | null>(null);
  const [activityTypeFilter, setActivityTypeFilter] = useState<string | null>(null);
  const [projectFilter, setProjectFilter] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [dateRange, setDateRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);
  const [pageSize] = useState(50);

  // Details modal state
  const [detailsModalVisible, setDetailsModalVisible] = useState(false);
  const [selectedEntry, setSelectedEntry] = useState<AuditLogEntry | null>(null);

  // Timezone formatting
  const { formatDateTime } = useTimezone();

  // Defer project fetch to first dropdown open
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [projectsLoading, setProjectsLoading] = useState(false);

  const handleProjectDropdownOpen = useCallback(async (open: boolean) => {
    if (open && !projectsLoaded) {
      setProjectsLoading(true);
      try {
        const response = await api.get<{ projects: Project[] }>('/projects');
        setProjects(response.data.projects || []);
        setProjectsLoaded(true);
      } catch (error) {
        console.error('Failed to fetch projects:', error);
      } finally {
        setProjectsLoading(false);
      }
    }
  }, [projectsLoaded]);

  const fetchAuditLog = useCallback(async (loadMore = false, token?: string | null) => {
    if (loadMore) {
      setLoadingMore(true);
    } else {
      setLoading(true);
      setEntries([]);
    }

    try {
      const params: Record<string, string> = {
        limit: String(pageSize),
      };

      if (loadMore && token) {
        params.nextToken = token;
      }

      if (activityTypeFilter) {
        params.activityType = activityTypeFilter;
      }

      if (projectFilter) {
        params.projectId = projectFilter;
      }

      if (dateRange) {
        params.startDate = dateRange[0].startOf('day').toISOString();
        params.endDate = dateRange[1].endOf('day').toISOString();
      }

      const response = await api.get<AuditLogResponse>('/settings/audit-log', { params });

      if (loadMore) {
        setEntries(prev => [...prev, ...response.data.entries]);
      } else {
        setEntries(response.data.entries);
      }
      setNextToken(response.data.nextToken);
    } catch (error) {
      console.error('Failed to fetch audit log:', error);
      message.error('Failed to load audit log');
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [pageSize, activityTypeFilter, projectFilter, dateRange]);

  // Initial fetch and refetch when filters change
  useEffect(() => {
    fetchAuditLog(false);
  }, [fetchAuditLog]);

  const handleExportCSV = async () => {
    try {
      // Build query params from current filters
      const params: Record<string, string> = {};
      if (activityTypeFilter) params.activityType = activityTypeFilter;
      if (projectFilter) params.projectId = projectFilter;
      if (dateRange && dateRange[0] && dateRange[1]) {
        params.startDate = dateRange[0].startOf('day').toISOString();
        params.endDate = dateRange[1].endOf('day').toISOString();
      }

      const response = await api.get('/settings/audit-log/export/csv', {
        params,
        responseType: 'blob',
      });

      // Create download link
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.download = `audit-log-${dayjs().format('YYYY-MM-DD')}.csv`;
      link.click();
      window.URL.revokeObjectURL(url);

      message.success('Audit log exported successfully (up to 10,000 entries)');
    } catch (error) {
      console.error('Failed to export audit log:', error);
      message.error('Failed to export audit log');
    }
  };

  const handleReset = () => {
    setActivityTypeFilter(null);
    setProjectFilter(null);
    setDateRange(null);
    setNextToken(null);
    setEntries([]);
  };

  // Harmonized column order: Timestamp → Source → Activity → User → Project → Description → IP
  const columns: ColumnsType<AuditLogEntry> = [
    {
      title: 'Timestamp',
      dataIndex: 'timestamp',
      key: 'timestamp',
      width: 180,
      render: (timestamp: string) => (
        <Text style={{ fontSize: '12px' }}>
          {formatDateTime(timestamp, true)}
        </Text>
      ),
    },
    {
      title: 'Source',
      key: 'source',
      width: 80,
      render: (_: unknown, record: AuditLogEntry) => {
        const source = record.details?.source;
        return source === 'portal' ? (
          <Tag color="blue">Portal</Tag>
        ) : source === 'gateway' ? (
          <Tag color="purple">Gateway</Tag>
        ) : (
          <Text type="secondary">-</Text>
        );
      },
    },
    {
      title: 'Activity',
      dataIndex: 'activityType',
      key: 'activityType',
      width: 140,
      render: (type: string) => (
        <Tag color={getActivityTypeColor(type)}>
          {getActivityTypeLabel(type)}
        </Tag>
      ),
    },
    {
      title: 'User',
      dataIndex: 'userEmail',
      key: 'userEmail',
      width: 180,
      ellipsis: true,
    },
    {
      title: 'Project',
      key: 'project',
      width: 200,
      render: (_: unknown, record: AuditLogEntry) => {
        const projectName = record.details?.project_name;
        const projectId = record.details?.project_id;

        // No project context
        if (!projectName && !projectId) {
          return <Text type="secondary">-</Text>;
        }

        // Show name + ID (2 lines, like projects list)
        return (
          <Space direction="vertical" size={0}>
            {projectName && (
              <Text style={{ fontSize: '13px' }}>{projectName}</Text>
            )}
            {projectId && (
              <Text type="secondary" style={{ fontSize: '11px' }}>
                {projectId}
              </Text>
            )}
          </Space>
        );
      },
    },
    {
      title: 'Environment',
      key: 'environment',
      width: 120,
      render: (_: unknown, record: AuditLogEntry) => {
        // Handle project promotion (has from_environment → to_environment)
        const fromEnv = record.details?.from_environment;
        const toEnv = record.details?.to_environment;
        if (fromEnv && toEnv) {
          return (
            <Space size={2}>
              <EnvironmentBadge environmentId={fromEnv as EnvironmentId} compact showTooltip={false} />
              <Text type="secondary">→</Text>
              <EnvironmentBadge environmentId={toEnv as EnvironmentId} compact showTooltip={false} />
            </Space>
          );
        }

        // Resource events where environment is relevant (null = Global)
        const resourceEventPrefixes = [
          'approver_', 'webhook_', 'project_', 'policy_',
        ];
        const isResourceEvent = resourceEventPrefixes.some(prefix =>
          record.activityType.startsWith(prefix)
        );

        const environment = record.details?.environment;

        // For resource events: null/undefined means Global
        if (isResourceEvent) {
          return <EnvironmentBadge environmentId={(environment || null) as EnvironmentId} />;
        }

        // For other events (auth, team, settings): null means not applicable
        if (!environment) {
          return <Text type="secondary">-</Text>;
        }
        return <EnvironmentBadge environmentId={environment as EnvironmentId} />;
      },
    },
    {
      title: 'Description',
      dataIndex: 'description',
      key: 'description',
      width: 280,
      render: (description: string) => (
        <Text style={{
          fontSize: '12px',
          display: '-webkit-box',
          WebkitLineClamp: 2,
          WebkitBoxOrient: 'vertical',
          overflow: 'hidden',
          lineHeight: '1.4',
        }}>
          {description}
        </Text>
      ),
    },
    {
      title: 'IP',
      dataIndex: 'ipAddress',
      key: 'ipAddress',
      width: 110,
      render: (ip: string | null) => ip || '-',
    },
    {
      title: '',
      key: 'actions',
      width: 50,
      render: (_: unknown, record: AuditLogEntry) => (
        <Tooltip title="View details">
          <Button
            type="text"
            size="small"
            icon={<EyeOutlined />}
            onClick={() => {
              setSelectedEntry(record);
              setDetailsModalVisible(true);
            }}
          />
        </Tooltip>
      ),
    },
  ];

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div>
        <Title level={2}>
          <SafetyOutlined /> Audit Log
        </Title>
        <Text type="secondary">
          View security events, configuration changes, and user activity
        </Text>
      </div>

      {/* Info note about approval workflow events */}
      <Alert
        message="Approval workflow events (requests, decisions, notifications) are shown in the Requests page"
        type="info"
        showIcon
        icon={<InfoCircleOutlined />}
      />

      {/* Filters */}
      <Card>
        <Space wrap size="middle">
          <Space>
            <FilterOutlined />
            <Text strong>Filters:</Text>
          </Space>

          <Select
            placeholder="Activity Type"
            style={{ width: 200 }}
            allowClear
            value={activityTypeFilter}
            onChange={setActivityTypeFilter}
          >
            {activityTypeOptions.map(option => (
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
              const project = projects.find(p => p.projectId === option?.value);
              if (!project) return false;
              const searchLower = input.toLowerCase();
              return (
                project.projectName.toLowerCase().includes(searchLower) ||
                project.projectId.toLowerCase().includes(searchLower)
              );
            }}
            optionLabelProp="label"
          >
            {projects.map(project => (
              <Option
                key={project.projectId}
                value={project.projectId}
                label={project.projectName}
              >
                <Space direction="vertical" size={0}>
                  <Text>{project.projectName}</Text>
                  <Text type="secondary" style={{ fontSize: '11px' }}>
                    {project.projectId}
                  </Text>
                </Space>
              </Option>
            ))}
          </Select>

          <RangePicker
            value={dateRange}
            onChange={(dates) => setDateRange(dates as [dayjs.Dayjs, dayjs.Dayjs] | null)}
            disabledDate={(current) => current && current > dayjs().endOf('day')}
          />

          <Button icon={<ReloadOutlined />} onClick={handleReset}>
            Reset
          </Button>

          <Button
            type="primary"
            icon={<DownloadOutlined />}
            onClick={handleExportCSV}
            disabled={entries.length === 0}
          >
            Export CSV
          </Button>
        </Space>
      </Card>

      {/* Audit Log Table */}
      <Card>
        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
          </div>
        ) : entries.length === 0 ? (
          <Empty description="No activity found for the selected filters" />
        ) : (
          <>
            <Table
              columns={columns}
              dataSource={entries}
              rowKey="id"
              pagination={false}
              size="middle"
              scroll={{ x: 800 }}
            />
            {nextToken && (
              <div style={{ textAlign: 'center', marginTop: 16 }}>
                <Button
                  onClick={() => fetchAuditLog(true, nextToken)}
                  loading={loadingMore}
                >
                  Load More
                </Button>
              </div>
            )}
            <div style={{ textAlign: 'center', marginTop: 8 }}>
              <Text type="secondary">Showing {entries.length} entries</Text>
            </div>
          </>
        )}
      </Card>

      {/* Details Modal */}
      <Modal
        title={
          <Space>
            <EyeOutlined />
            <span>Activity Details</span>
          </Space>
        }
        open={detailsModalVisible}
        onCancel={() => {
          setDetailsModalVisible(false);
          setSelectedEntry(null);
        }}
        footer={[
          <Button key="close" onClick={() => setDetailsModalVisible(false)}>
            Close
          </Button>,
        ]}
        width={700}
      >
        {selectedEntry && (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Descriptions bordered column={1} size="small">
              <Descriptions.Item label="Timestamp">
                {formatDateTime(selectedEntry.timestamp, true)}
              </Descriptions.Item>
              <Descriptions.Item label="Activity Type">
                <Tag color={getActivityTypeColor(selectedEntry.activityType)}>
                  {getActivityTypeLabel(selectedEntry.activityType)}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="User">
                {selectedEntry.userEmail}
              </Descriptions.Item>
              <Descriptions.Item label="Description">
                {selectedEntry.description}
              </Descriptions.Item>
              <Descriptions.Item label="IP Address">
                {selectedEntry.ipAddress || '-'}
              </Descriptions.Item>
              <Descriptions.Item label="Activity ID">
                <Text copyable code style={{ fontSize: '11px' }}>
                  {selectedEntry.id}
                </Text>
              </Descriptions.Item>
            </Descriptions>

            {selectedEntry.details && Object.keys(selectedEntry.details).length > 0 && (
              <Card
                title="Additional Details"
                size="small"
                style={{ marginTop: 16 }}
              >
                <Descriptions bordered column={1} size="small">
                  {Object.entries(selectedEntry.details)
                    .filter(([key]) => !['source'].includes(key)) // source already shown in table
                    .map(([key, value]) => {
                      // Format value for display
                      let displayValue: React.ReactNode;
                      if (Array.isArray(value)) {
                        // Format arrays as comma-separated text (e.g., environment_access)
                        displayValue = value.length > 0 ? value.join(', ') : '-';
                      } else if (value === null || value === undefined) {
                        displayValue = <Text type="secondary">-</Text>;
                      } else if (typeof value === 'object') {
                        displayValue = (
                          <pre style={{ margin: 0, fontSize: '11px', whiteSpace: 'pre-wrap' }}>
                            {JSON.stringify(value, null, 2)}
                          </pre>
                        );
                      } else {
                        displayValue = String(value);
                      }

                      return (
                        <Descriptions.Item
                          key={key}
                          label={key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())}
                        >
                          {displayValue}
                        </Descriptions.Item>
                      );
                    })}
                </Descriptions>
              </Card>
            )}
          </Space>
        )}
      </Modal>
    </Space>
  );
}
