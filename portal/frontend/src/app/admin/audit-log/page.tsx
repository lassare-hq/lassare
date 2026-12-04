'use client';

/**
 * Admin Audit Log Viewer
 *
 * Audit log viewer with filters.
 *
 * Features:
 * - Chronological list of ALL admin actions
 * - Filter by admin_user, action_type, company, date_range
 * - Show before/after values for data modifications
 * - Display action reason for sensitive operations
 * - Export capability for compliance
 * - Search by admin email or target resource
 *
 * Security:
 * - Requires admin authentication with viewer+ role
 * - All admins can view audit log (transparency)
 */

import React, { useState, useEffect } from 'react';
import {
  Table,
  Card,
  Space,
  Input,
  Select,
  DatePicker,
  Button,
  Tag,
  Descriptions,
  Modal,
  Alert,
  Tooltip,
  App,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  SearchOutlined,
  ReloadOutlined,
  FilterOutlined,
  DownloadOutlined,
  InfoCircleOutlined,
  ClearOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import { formatAdminDateTime } from '@/utils/admin-format';
import adminApi from '@/services/admin-api-client';

dayjs.extend(relativeTime);

const { RangePicker } = DatePicker;
const { Option } = Select;

interface AuditLogEntry {
  timestamp: string;
  admin_user_id: string;
  admin_email: string;
  action_type: string;
  target_type: string;
  target_id: string;
  ip_address?: string;
  metadata: Record<string, any>;
}

interface AuditLogResponse {
  entries: AuditLogEntry[];
  total_count: number;
  start_date: string;
  end_date: string;
}

function AuditLogPageContent() {
  // Use App.useApp() hook to get modal instance that works in Next.js client components
  const { modal } = App.useApp();

  // State
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState<AuditLogResponse>({
    entries: [],
    total_count: 0,
    start_date: '',
    end_date: '',
  });

  const [filters, setFilters] = useState({
    admin_user_id: '',
    action_type: '',
    company_id: '',
    start_date: dayjs().subtract(30, 'days').toISOString(),
    end_date: dayjs().toISOString(),
  });

  const [searchText, setSearchText] = useState('');

  // Reset all filters to defaults
  const resetFilters = () => {
    setSearchText('');
    setFilters({
      admin_user_id: '',
      action_type: '',
      company_id: '',
      start_date: dayjs().subtract(30, 'days').toISOString(),
      end_date: dayjs().toISOString(),
    });
  };

  // Fetch audit log
  const fetchAuditLog = async () => {
    setLoading(true);

    try {
      const params: Record<string, string> = {
        start_date: filters.start_date,
        end_date: filters.end_date,
      };

      if (filters.admin_user_id) params.admin_user_id = filters.admin_user_id;
      if (filters.action_type) params.action_type = filters.action_type;
      if (filters.company_id) params.company_id = filters.company_id;

      // Call real backend API via admin API client
      const response = await adminApi.get<AuditLogResponse>('/admin/audit-log', {
        params,
      });

      setData(response.data);
    } catch (error) {
      console.error('Failed to fetch audit log:', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchAuditLog();
  }, []);

  // Client-side search
  const filteredEntries = data.entries.filter(
    entry =>
      entry.admin_email.toLowerCase().includes(searchText.toLowerCase()) ||
      entry.action_type.toLowerCase().includes(searchText.toLowerCase()) ||
      entry.target_id.toLowerCase().includes(searchText.toLowerCase())
  );

  // Format before/after changes (e.g., "status: active → suspended")
  const formatChanges = (before: Record<string, unknown>, after: Record<string, unknown>) => {
    const changes: { field: string; from: string; to: string }[] = [];

    const allKeys = new Set([...Object.keys(before || {}), ...Object.keys(after || {})]);
    allKeys.forEach(key => {
      const fromVal = before?.[key];
      const toVal = after?.[key];
      if (fromVal !== toVal) {
        const formatValue = (val: unknown): string => {
          if (val === null || val === undefined) return 'none';
          if (typeof val === 'number') return val.toLocaleString();
          if (typeof val === 'string' && val.includes('T')) {
            // ISO date - format nicely
            return dayjs(val).format('YYYY-MM-DD HH:mm');
          }
          return String(val);
        };

        const fieldLabel = key
          .replace(/_/g, ' ')
          .replace(/([A-Z])/g, ' $1')
          .replace(/^./, str => str.toUpperCase())
          .trim();

        changes.push({
          field: fieldLabel,
          from: formatValue(fromVal),
          to: formatValue(toVal),
        });
      }
    });

    return changes;
  };

  // Action type color mapping (shared across dashboard, audit log, company details)
  const getActionTypeColor = (actionType: string): string => {
    const colors: Record<string, string> = {
      // Destructive/Dangerous (red/volcano)
      company_suspend: 'red',
      closure_initiated_by_admin: 'red',
      deletion_expedited_by_admin: 'red',
      user_disabled: 'red',
      dlq_purge: 'volcano',
      expired: 'red',
      // Closure-related (orange)
      closure_cancelled_by_admin: 'orange',
      closure_extended_by_admin: 'orange',
      // Positive/Recovery (green)
      company_unsuspend: 'green',
      user_enabled: 'green',
      decision: 'green',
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
      // Ownership/Access (purple/magenta)
      ownership_transferred: 'purple',
      password_reset_forced: 'magenta',
      escalated: 'volcano',
    };
    return colors[actionType] || 'default';
  };

  // Show detailed action modal
  const showMetadataModal = (entry: AuditLogEntry) => {
    const metadata = entry.metadata || {};
    const companyName = metadata.company_name;

    modal.info({
      title: 'Action Details',
      content: (
        <div>
          <Descriptions bordered column={1} size="small">
            <Descriptions.Item label="Timestamp">
              {formatAdminDateTime(entry.timestamp)}
            </Descriptions.Item>
            <Descriptions.Item label="Admin">
              <div>
                <div>{entry.admin_email}</div>
                <div style={{ fontSize: '11px', color: '#888' }}>
                  ID: {entry.admin_user_id}
                </div>
              </div>
            </Descriptions.Item>
            <Descriptions.Item label="Action">
              <Tag color={getActionTypeColor(entry.action_type)}>{entry.action_type}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Target">
              {entry.target_type}
              {companyName && (
                <>
                  : <strong>{companyName}</strong>
                </>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="Target ID">
              <Typography.Text copyable={{ text: entry.target_id, tooltips: ['Copy', 'Copied!'] }}>
                <code>{entry.target_id}</code>
              </Typography.Text>
            </Descriptions.Item>
            {metadata.company_id && (
              <Descriptions.Item label="Company ID">
                <Typography.Text copyable={{ text: metadata.company_id, tooltips: ['Copy', 'Copied!'] }}>
                  <code>{metadata.company_id}</code>
                </Typography.Text>
              </Descriptions.Item>
            )}
            {metadata.webhook_name && (
              <Descriptions.Item label="Webhook Name">{metadata.webhook_name}</Descriptions.Item>
            )}
            {entry.ip_address && (
              <Descriptions.Item label="IP Address">{entry.ip_address}</Descriptions.Item>
            )}
          </Descriptions>

          {metadata.reason && (
            <div style={{ marginTop: '16px' }}>
              <h4>Reason:</h4>
              <p>{metadata.reason}</p>
            </div>
          )}

          {metadata.before && metadata.after && (
            <div style={{ marginTop: '16px' }}>
              <h4>Changes:</h4>
              <div style={{ backgroundColor: '#f5f5f5', padding: '12px', borderRadius: '4px' }}>
                {formatChanges(metadata.before as Record<string, unknown>, metadata.after as Record<string, unknown>).map((change, idx) => (
                  <div key={idx} style={{ marginBottom: '8px' }}>
                    <strong>{change.field}:</strong>{' '}
                    <span style={{ color: '#666' }}>{change.from}</span>
                    <span style={{ margin: '0 8px' }}>→</span>
                    <span style={{ color: '#1890ff', fontWeight: 500 }}>{change.to}</span>
                  </div>
                ))}
                {formatChanges(metadata.before as Record<string, unknown>, metadata.after as Record<string, unknown>).length === 0 && (
                  <span style={{ color: '#999' }}>No changes detected</span>
                )}
              </div>
            </div>
          )}

          {metadata.before && !metadata.after && (
            <div style={{ marginTop: '16px' }}>
              <h4>Previous State:</h4>
              <pre style={{ backgroundColor: '#f5f5f5', padding: '8px', borderRadius: '4px' }}>
                {JSON.stringify(metadata.before, null, 2)}
              </pre>
            </div>
          )}

          {metadata.after && !metadata.before && (
            <div style={{ marginTop: '16px' }}>
              <h4>New State:</h4>
              <pre style={{ backgroundColor: '#f5f5f5', padding: '8px', borderRadius: '4px' }}>
                {JSON.stringify(metadata.after, null, 2)}
              </pre>
            </div>
          )}

          {Object.keys(metadata).length > 0 &&
            !metadata.reason &&
            !metadata.before &&
            !metadata.after && (
              <div style={{ marginTop: '16px' }}>
                <h4>Details:</h4>
                <pre style={{ backgroundColor: '#f5f5f5', padding: '8px', borderRadius: '4px' }}>
                  {JSON.stringify(metadata, null, 2)}
                </pre>
              </div>
            )}
        </div>
      ),
      width: 700,
    });
  };

  // Export to CSV
  const handleExport = () => {
    const csvHeaders = [
      'Timestamp',
      'Admin Email',
      'Action Type',
      'Target Type',
      'Target ID',
      'IP Address',
      'Metadata',
    ];

    const csvRows = filteredEntries.map(entry => [
      entry.timestamp,
      entry.admin_email,
      entry.action_type,
      entry.target_type,
      entry.target_id,
      entry.ip_address || '',
      JSON.stringify(entry.metadata),
    ]);

    const csvContent = [
      csvHeaders.join(','),
      ...csvRows.map(row => row.map(field => `"${field}"`).join(',')),
    ].join('\n');

    const blob = new Blob([csvContent], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit-log-${dayjs().format('YYYY-MM-DD')}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  // Harmonized column order: Timestamp → Source → Activity → User → Target → Description → IP
  const columns: ColumnsType<AuditLogEntry> = [
    {
      title: 'Timestamp',
      dataIndex: 'timestamp',
      key: 'timestamp',
      width: 160,
      render: (date: string) => (
        <Tooltip title={dayjs(date).fromNow()}>
          <span style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>{formatAdminDateTime(date)}</span>
        </Tooltip>
      ),
      sorter: (a, b) => dayjs(a.timestamp).unix() - dayjs(b.timestamp).unix(),
      defaultSortOrder: 'descend',
    },
    {
      title: 'Source',
      key: 'source',
      width: 80,
      render: () => <Tag color="orange">Admin</Tag>,
    },
    {
      title: 'Activity',
      dataIndex: 'action_type',
      key: 'action_type',
      width: 160,
      render: (type: string) => (
        <Tag color={getActionTypeColor(type)}>{type.replace(/_/g, ' ').toUpperCase()}</Tag>
      ),
    },
    {
      title: 'User',
      dataIndex: 'admin_email',
      key: 'admin_email',
      width: 200,
      ellipsis: true,
      render: (email: string) => <span>{email}</span>,
    },
    {
      title: 'Target',
      key: 'target',
      width: 200,
      render: (_, record: AuditLogEntry) => {
        const companyName = record.metadata?.company_name;
        return (
          <Space direction="vertical" size={0}>
            <Tag color="blue">{record.target_type}</Tag>
            {companyName ? (
              <>
                <strong style={{ fontSize: '12px' }}>{companyName}</strong>
                <Typography.Text
                  copyable={{ text: record.target_id, tooltips: ['Copy', 'Copied!'] }}
                  style={{ fontSize: '10px', color: '#999' }}
                >
                  {record.target_id.length > 12 ? `${record.target_id.slice(0, 12)}...` : record.target_id}
                </Typography.Text>
              </>
            ) : (
              <Typography.Text
                copyable={{ text: record.target_id, tooltips: ['Copy', 'Copied!'] }}
                style={{ fontSize: '11px' }}
              >
                {record.target_id.length > 16 ? `${record.target_id.slice(0, 16)}...` : record.target_id}
              </Typography.Text>
            )}
          </Space>
        );
      },
    },
    {
      title: 'IP',
      dataIndex: 'ip_address',
      key: 'ip_address',
      width: 140,
      render: (ip?: string) => (ip ? <code>{ip}</code> : <span style={{ color: '#999' }}>—</span>),
    },
    {
      title: '',
      key: 'details',
      width: 100,
      render: (_, record: AuditLogEntry) => (
        <Button
          size="small"
          icon={<InfoCircleOutlined />}
          onClick={() => showMetadataModal(record)}
        >
          Details
        </Button>
      ),
    },
  ];

  return (
    <div style={{ padding: '24px' }}>
      {/* Page Header */}
      <div style={{ marginBottom: '24px' }}>
        <h1>Audit Log</h1>
        <p style={{ color: '#666' }}>View all admin actions and system events for compliance and security monitoring</p>
      </div>

      {/* Info Alert */}
      <Alert
        message="Audit Log Information"
        description="This log records all administrative actions, including user management, company modifications, and system configurations. All entries are immutable and retained for compliance purposes."
        type="info"
        showIcon
        style={{ marginBottom: '16px' }}
      />

      {/* Filters */}
      <Card style={{ marginBottom: '16px' }}>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Space size="middle" wrap>
            <Input
              placeholder="Search audit log..."
              prefix={<SearchOutlined />}
              value={searchText}
              onChange={e => setSearchText(e.target.value)}
              style={{ width: 300 }}
              allowClear
            />

            <Select
              placeholder="Filter by action type"
              value={filters.action_type || undefined}
              onChange={value => setFilters({ ...filters, action_type: value || '' })}
              style={{ width: 200 }}
              allowClear
            >
              <Option value="company_suspend">Company Suspend</Option>
              <Option value="company_unsuspend">Company Unsuspend</Option>
              <Option value="circuit_breaker_reset">
                Circuit Breaker Reset
              </Option>
              <Option value="dlq_retry">DLQ Retry</Option>
              <Option value="dlq_purge">DLQ Purge</Option>
            </Select>

            <Input
              placeholder="Filter by company ID"
              value={filters.company_id}
              onChange={e => setFilters({ ...filters, company_id: e.target.value })}
              style={{ width: 200 }}
              allowClear
            />

            <RangePicker
              value={[dayjs(filters.start_date), dayjs(filters.end_date)]}
              onChange={dates => {
                if (dates && dates[0] && dates[1]) {
                  setFilters({
                    ...filters,
                    start_date: dates[0].toISOString(),
                    end_date: dates[1].toISOString(),
                  });
                }
              }}
            />
          </Space>

          <Space>
            <Button type="primary" icon={<FilterOutlined />} onClick={fetchAuditLog}>
              Apply Filters
            </Button>
            <Button icon={<ClearOutlined />} onClick={resetFilters}>
              Reset Filters
            </Button>
            <Button icon={<ReloadOutlined />} onClick={fetchAuditLog}>
              Refresh
            </Button>
            <Button icon={<DownloadOutlined />} onClick={handleExport}>
              Export CSV
            </Button>
          </Space>
        </Space>
      </Card>

      {/* Audit Log Table */}
      <Card>
        <Table
          columns={columns}
          dataSource={filteredEntries}
          rowKey={record => `${record.timestamp}-${record.admin_user_id}`}
          loading={loading}
          pagination={{
            total: filteredEntries.length,
            showTotal: total => `Total ${total} entries`,
            showSizeChanger: true,
            defaultPageSize: 50,
          }}
        />
      </Card>
    </div>
  );
}

// Wrap with App component to enable App.useApp() hook for modal
export default function AuditLogPage() {
  return (
    <App>
      <AuditLogPageContent />
    </App>
  );
}
