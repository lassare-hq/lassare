/**
 * Delivery Logs Component
 *
 * Displays webhook delivery attempts with pagination and DLQ links.
 *
 * Features:
 * - Timeline view of delivery attempts
 * - Success/failure status with color coding
 * - HTTP status codes and error messages
 * - Link to DLQ for failed events
 * - Pagination for large log sets
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Card,
  Timeline,
  Typography,
  Space,
  Tag,
  Button,
  Pagination,
  Empty,
  Spin,
  message,
  Tooltip,
} from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  ClockCircleOutlined,
  LinkOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Text } = Typography;

interface DeliveryLog {
  logId: string;
  webhookId: string;
  projectId?: string;
  requestId?: string;
  eventType: string;
  url?: string;
  status: 'success' | 'failure';
  httpStatusCode?: number;
  responseTimeMs?: number;
  errorMessage?: string;
  attemptNumber?: number;
  dlqMessageId?: string;
  createdAt: string;
}

interface DeliveryLogsProps {
  webhookId: string;
}

export default function DeliveryLogs({ webhookId }: DeliveryLogsProps): React.JSX.Element {
  const { formatDateTime, formatRelative } = useTimezone();
  const [logs, setLogs] = useState<DeliveryLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [currentPage, setCurrentPage] = useState(1);
  const [total, setTotal] = useState(0);
  const pageSize = 10;

  useEffect(() => {
    fetchDeliveryLogs();
  }, [webhookId, currentPage]);

  const fetchDeliveryLogs = async () => {
    setLoading(true);
    try {
      // Call real API endpoint with pagination
      const response = await api.get(`/webhooks/${webhookId}/delivery-logs`, {
        params: {
          limit: pageSize,
          offset: (currentPage - 1) * pageSize,
        },
      });

      // Map backend response to frontend DeliveryLog interface
      const logsData = response.data.logs || response.data;
      const mappedLogs: DeliveryLog[] = (Array.isArray(logsData) ? logsData : []).map(
        (log: any) => ({
          logId: log.logId || log.log_id,
          webhookId: log.webhookId || log.webhook_id,
          projectId: log.projectId || log.project_id,
          requestId: log.requestId || log.request_id,
          eventType: log.eventType || log.event_type,
          url: log.url,
          status: log.status === 'failed' ? 'failure' : log.status,
          httpStatusCode: log.httpStatusCode || log.http_status_code || log.statusCode || log.status_code,
          responseTimeMs: log.responseTimeMs || log.response_time_ms,
          errorMessage: log.errorMessage || log.error_message,
          attemptNumber: log.attemptNumber || log.attempt_number,
          dlqMessageId: log.dlqMessageId || log.dlq_message_id,
          createdAt: log.createdAt || log.created_at || log.timestamp,
        }),
      );

      setLogs(mappedLogs);
      setTotal(response.data.total || 0);
    } catch (error) {
      message.error('Failed to load delivery logs');
      console.error(error);
    } finally {
      setLoading(false);
    }
  };

  const handleViewDLQ = (dlqMessageId: string) => {
    // TODO: Navigate to DLQ viewer or open modal
    message.info(`Opening DLQ entry: ${dlqMessageId}`);
  };

  const getStatusColor = (status: string): string => {
    return status === 'success' ? 'green' : 'red';
  };

  const getStatusIcon = (status: string): React.ReactNode => {
    return status === 'success' ? (
      <CheckCircleOutlined style={{ color: '#52c41a' }} />
    ) : (
      <CloseCircleOutlined style={{ color: '#ff4d4f' }} />
    );
  };

  // Use useTimezone hook's formatRelative for consistent formatting

  if (loading) {
    return (
      <Card title="Delivery Logs">
        <div style={{ textAlign: 'center', padding: '48px' }}>
          <Spin size="large" />
        </div>
      </Card>
    );
  }

  if (logs.length === 0) {
    return (
      <Card title="Delivery Logs">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No delivery attempts yet" />
      </Card>
    );
  }

  return (
    <Card
      title={
        <Space>
          <ClockCircleOutlined />
          <span>Delivery Logs</span>
          <Tag>{total} total deliveries</Tag>
        </Space>
      }
      extra={
        <Text type="secondary" style={{ fontSize: '12px' }}>
          Last 30 days
        </Text>
      }
    >
      <Timeline
        items={logs.map(log => ({
          color: getStatusColor(log.status),
          dot: getStatusIcon(log.status),
          children: (
            <Space direction="vertical" size={4} style={{ width: '100%' }}>
              {/* Header */}
              <Space wrap>
                <Tag color={log.status === 'success' ? 'success' : 'error'}>
                  {log.status.toUpperCase()}
                </Tag>
                <Tag color="blue">{log.eventType}</Tag>
                {log.httpStatusCode && (
                  <Tag color={log.httpStatusCode >= 200 && log.httpStatusCode < 300 ? 'green' : 'red'}>
                    HTTP {log.httpStatusCode}
                  </Tag>
                )}
                {log.responseTimeMs !== undefined && (
                  <Tag color="default">{log.responseTimeMs}ms</Tag>
                )}
                {log.attemptNumber && log.attemptNumber > 1 && (
                  <Tag color="orange">Attempt #{log.attemptNumber}</Tag>
                )}
              </Space>

              {/* URL */}
              {log.url && (
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  URL: <Text code style={{ fontSize: '11px' }}>{log.url}</Text>
                </Text>
              )}

              {/* Request ID (if available - for Gateway integration) */}
              {log.requestId && (
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  Request ID:{' '}
                  <Text code copyable style={{ fontSize: '11px' }}>
                    {log.requestId}
                  </Text>
                </Text>
              )}

              {/* Error Message */}
              {log.errorMessage && (
                <Text type="danger" style={{ fontSize: '12px' }}>
                  <WarningOutlined /> {log.errorMessage}
                </Text>
              )}

              {/* DLQ Link */}
              {log.dlqMessageId && (
                <Tooltip title="This event was moved to the Dead Letter Queue after all retries failed">
                  <Button
                    type="link"
                    size="small"
                    icon={<LinkOutlined />}
                    onClick={() => handleViewDLQ(log.dlqMessageId!)}
                    style={{ padding: 0, height: 'auto', fontSize: '12px' }}
                  >
                    View in DLQ: {log.dlqMessageId}
                  </Button>
                </Tooltip>
              )}

              {/* Timestamp */}
              <Text type="secondary" style={{ fontSize: '11px' }}>
                {formatRelative(log.createdAt)} ({formatDateTime(log.createdAt)})
              </Text>
            </Space>
          ),
        }))}
      />

      {/* Pagination */}
      {total > pageSize && (
        <div style={{ marginTop: '24px', textAlign: 'center' }}>
          <Pagination
            current={currentPage}
            total={total}
            pageSize={pageSize}
            onChange={setCurrentPage}
            showSizeChanger={false}
            showTotal={total => `Total ${total} deliveries`}
          />
        </div>
      )}
    </Card>
  );
}
