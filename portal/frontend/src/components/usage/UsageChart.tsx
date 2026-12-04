/**
 * Usage Chart Component
 *
 * Displays usage metrics trend chart comparing current and previous periods.
 *
 * Features:
 * - Bar chart for current vs previous period comparison
 * - Request breakdown (approved, rejected, pending, expired)
 * - Webhook delivery statistics
 * - Responsive design
 * - Accessible labels
 */

'use client';

import React from 'react';
import { Column } from '@ant-design/plots';
import { Space, Typography, Statistic, Row, Col, Card } from 'antd';
import { ArrowUpOutlined, ArrowDownOutlined, MinusOutlined } from '@ant-design/icons';

const { Text } = Typography;

interface UsageStats {
  period: string;
  periodType: 'daily' | 'monthly';
  totalRequests: number;
  approvedCount: number;
  rejectedCount: number;
  pendingCount: number;
  expiredCount: number;
  webhookDeliveries: number;
  webhookFailures: number;
}

interface UsageChartProps {
  currentPeriod: UsageStats;
  previousPeriod?: UsageStats;
  periodType: 'daily' | 'monthly';
}

export default function UsageChart({
  currentPeriod,
  previousPeriod,
  periodType: _periodType,
}: UsageChartProps): React.JSX.Element {
  // Prepare chart data
  const chartData = [
    {
      category: 'Approved',
      value: currentPeriod.approvedCount,
      type: 'Current',
    },
    {
      category: 'Rejected',
      value: currentPeriod.rejectedCount,
      type: 'Current',
    },
    {
      category: 'Pending',
      value: currentPeriod.pendingCount,
      type: 'Current',
    },
    {
      category: 'Expired',
      value: currentPeriod.expiredCount,
      type: 'Current',
    },
  ];

  if (previousPeriod) {
    chartData.push(
      {
        category: 'Approved',
        value: previousPeriod.approvedCount,
        type: 'Previous',
      },
      {
        category: 'Rejected',
        value: previousPeriod.rejectedCount,
        type: 'Previous',
      },
      {
        category: 'Pending',
        value: previousPeriod.pendingCount,
        type: 'Previous',
      },
      {
        category: 'Expired',
        value: previousPeriod.expiredCount,
        type: 'Previous',
      }
    );
  }

  // Chart configuration
  const config = {
    data: chartData,
    xField: 'category',
    yField: 'value',
    seriesField: 'type',
    isGroup: true,
    columnStyle: {
      radius: [4, 4, 0, 0],
    },
    color: ['#1890ff', '#d9d9d9'],
    legend: {
      position: 'top-right' as const,
    },
    label: {
      position: 'top' as const,
      style: {
        fill: '#000000',
        opacity: 0.6,
      },
    },
    xAxis: {
      label: {
        autoHide: true,
        autoRotate: false,
      },
    },
    meta: {
      value: {
        alias: 'Requests',
      },
    },
  };

  // Calculate change percentage
  const calculateChange = (current: number, previous: number | undefined): React.JSX.Element => {
    if (!previous || previous === 0) {
      return (
        <Space>
          <MinusOutlined style={{ fontSize: '12px', color: '#8c8c8c' }} />
          <Text type="secondary" style={{ fontSize: '12px' }}>
            N/A
          </Text>
        </Space>
      );
    }

    const change = ((current - previous) / previous) * 100;
    const isIncrease = change > 0;
    const isNoChange = change === 0;

    if (isNoChange) {
      return (
        <Space>
          <MinusOutlined style={{ fontSize: '12px', color: '#8c8c8c' }} />
          <Text type="secondary" style={{ fontSize: '12px' }}>
            No change
          </Text>
        </Space>
      );
    }

    return (
      <Space>
        {isIncrease ? (
          <ArrowUpOutlined style={{ fontSize: '12px', color: '#52c41a' }} />
        ) : (
          <ArrowDownOutlined style={{ fontSize: '12px', color: '#ff4d4f' }} />
        )}
        <Text
          style={{
            fontSize: '12px',
            color: isIncrease ? '#52c41a' : '#ff4d4f',
          }}
        >
          {Math.abs(change).toFixed(1)}%
        </Text>
      </Space>
    );
  };

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      {/* Summary Statistics */}
      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <Statistic
              title="Total Requests"
              value={currentPeriod.totalRequests}
              suffix={calculateChange(currentPeriod.totalRequests, previousPeriod?.totalRequests)}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <Statistic
              title="Webhook Deliveries"
              value={currentPeriod.webhookDeliveries}
              suffix={calculateChange(
                currentPeriod.webhookDeliveries,
                previousPeriod?.webhookDeliveries
              )}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <Statistic
              title="Success Rate"
              value={
                currentPeriod.totalRequests > 0
                  ? ((currentPeriod.approvedCount / currentPeriod.totalRequests) * 100).toFixed(1)
                  : 0
              }
              suffix="%"
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6}>
          <Card size="small">
            <Statistic
              title="Webhook Failures"
              value={currentPeriod.webhookFailures}
              valueStyle={{
                color: currentPeriod.webhookFailures > 0 ? '#ff4d4f' : undefined,
              }}
              suffix={calculateChange(
                currentPeriod.webhookFailures,
                previousPeriod?.webhookFailures
              )}
            />
          </Card>
        </Col>
      </Row>

      {/* Chart */}
      <div style={{ height: '300px' }}>
        <Column {...config} />
      </div>

      {/* Period Labels */}
      <Space style={{ width: '100%', justifyContent: 'center' }}>
        <Text type="secondary" style={{ fontSize: '12px' }}>
          Comparing: <Text strong>{currentPeriod.period}</Text> vs{' '}
          <Text strong>{previousPeriod?.period || 'N/A'}</Text>
        </Text>
      </Space>
    </Space>
  );
}
