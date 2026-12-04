/**
 * Activity Table Component
 *
 * Table displaying notification delivery history:
 * - Sortable columns
 * - Status badges
 * - Expandable rows with details
 *
 * Unified Notification Channel Architecture
 */

'use client';

import React from 'react';
import {
  Table,
  Tag,
  Typography,
  Space,
  Tooltip,
} from 'antd';
import {
  MailOutlined,
  SlackOutlined,
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ClockCircleOutlined,
} from '@ant-design/icons';
import type { ColumnsType, TableProps } from 'antd/es/table';
import { useTimezone } from '@/hooks/useTimezone';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';

dayjs.extend(relativeTime);

const { Text, Paragraph } = Typography;

interface ActivityEntry {
  notificationId: string;
  projectId: string;
  requestId?: string;
  channel: 'email' | 'slack' | 'webhook';
  recipient: string;
  status: 'sent' | 'failed' | 'pending';
  timestamp: string;
  latencyMs?: number;
  responseCode?: number;
  errorMessage?: string;
  eventType?: string;
}

interface ActivityTableProps {
  entries: ActivityEntry[];
  loading: boolean;
}

// Get icon for channel type
const getChannelIcon = (channel: string): React.ReactNode => {
  switch (channel) {
    case 'email':
      return <MailOutlined style={{ color: '#1890ff' }} />;
    case 'slack':
      return <SlackOutlined style={{ color: '#4A154B' }} />;
    case 'webhook':
      return <ApiOutlined style={{ color: '#52c41a' }} />;
    default:
      return null;
  }
};

// Get status badge
const getStatusTag = (status: string): React.ReactNode => {
  switch (status) {
    case 'sent':
      return (
        <Tag icon={<CheckCircleOutlined />} color="success">
          Sent
        </Tag>
      );
    case 'failed':
      return (
        <Tag icon={<CloseCircleOutlined />} color="error">
          Failed
        </Tag>
      );
    case 'pending':
      return (
        <Tag icon={<ClockCircleOutlined />} color="processing">
          Pending
        </Tag>
      );
    default:
      return <Tag>{status}</Tag>;
  }
};

export default function ActivityTable({
  entries,
  loading,
}: ActivityTableProps): React.JSX.Element {
  const { formatDateTime, formatRelative } = useTimezone();

  const columns: ColumnsType<ActivityEntry> = [
    {
      title: 'Timestamp',
      dataIndex: 'timestamp',
      key: 'timestamp',
      sorter: (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime(),
      defaultSortOrder: 'descend',
      render: (timestamp: string) => (
        <Tooltip title={formatDateTime(timestamp)}>
          <Text>{formatRelative(timestamp)}</Text>
        </Tooltip>
      ),
    },
    {
      title: 'Channel',
      dataIndex: 'channel',
      key: 'channel',
      filters: [
        { text: 'Email', value: 'email' },
        { text: 'Slack', value: 'slack' },
        { text: 'Webhook', value: 'webhook' },
      ],
      onFilter: (value, record) => record.channel === value,
      render: (channel: string) => (
        <Space>
          {getChannelIcon(channel)}
          <Text style={{ textTransform: 'capitalize' }}>{channel}</Text>
        </Space>
      ),
    },
    {
      title: 'Recipient',
      dataIndex: 'recipient',
      key: 'recipient',
      ellipsis: true,
      render: (recipient: string) => (
        <Tooltip title={recipient}>
          <Text style={{ maxWidth: 200 }} ellipsis>
            {recipient}
          </Text>
        </Tooltip>
      ),
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      filters: [
        { text: 'Sent', value: 'sent' },
        { text: 'Failed', value: 'failed' },
        { text: 'Pending', value: 'pending' },
      ],
      onFilter: (value, record) => record.status === value,
      render: (status: string) => getStatusTag(status),
    },
    {
      title: 'Latency',
      dataIndex: 'latencyMs',
      key: 'latencyMs',
      sorter: (a, b) => (a.latencyMs || 0) - (b.latencyMs || 0),
      render: (latencyMs?: number) =>
        latencyMs ? (
          <Tag color={latencyMs < 1000 ? 'green' : latencyMs < 5000 ? 'orange' : 'red'}>
            {latencyMs}ms
          </Tag>
        ) : (
          <Text type="secondary">-</Text>
        ),
    },
    {
      title: 'Response',
      dataIndex: 'responseCode',
      key: 'responseCode',
      render: (responseCode?: number) =>
        responseCode ? (
          <Tag color={responseCode < 400 ? 'green' : 'red'}>HTTP {responseCode}</Tag>
        ) : (
          <Text type="secondary">-</Text>
        ),
    },
  ];

  // Expandable row for error details
  const expandedRowRender = (record: ActivityEntry): React.ReactNode => {
    if (!record.errorMessage && !record.eventType && !record.requestId) {
      return null;
    }

    return (
      <div style={{ padding: '8px 0' }}>
        {record.eventType && (
          <Paragraph style={{ marginBottom: 8 }}>
            <Text strong>Event Type: </Text>
            <Tag>{record.eventType}</Tag>
          </Paragraph>
        )}
        {record.requestId && (
          <Paragraph style={{ marginBottom: 8 }}>
            <Text strong>Request ID: </Text>
            <Text code>{record.requestId}</Text>
          </Paragraph>
        )}
        {record.errorMessage && (
          <Paragraph style={{ marginBottom: 0 }}>
            <Text strong>Error: </Text>
            <Text type="danger">{record.errorMessage}</Text>
          </Paragraph>
        )}
      </div>
    );
  };

  const tableProps: TableProps<ActivityEntry> = {
    columns,
    dataSource: entries,
    rowKey: 'notificationId',
    loading,
    pagination: false,
    expandable: {
      expandedRowRender,
      rowExpandable: (record) =>
        !!(record.errorMessage || record.eventType || record.requestId),
    },
    size: 'middle',
  };

  return <Table {...tableProps} />;
}
