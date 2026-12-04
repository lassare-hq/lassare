/**
 * Analytics Page
 *
 * Displays usage analytics and metrics:
 * - Request volume over time (approval rate, rejection rate, timeout rate)
 * - Response time metrics (p50, p95, p99)
 * - Top projects by request volume
 * - API key usage statistics
 * - Environment-specific metrics
 * - Custom date range selection
 */

'use client';

import React from 'react';
import { Typography, Card, Empty, Space, Button } from 'antd';
import { BarChartOutlined, DownloadOutlined } from '@ant-design/icons';

const { Title, Text } = Typography;

export default function AnalyticsPage(): React.JSX.Element {
  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <div>
        <Title level={2}>Analytics</Title>
        <Text type="secondary">
          Monitor usage metrics and performance across your projects
        </Text>
      </div>

      <Card>
        <Empty
          image={<BarChartOutlined style={{ fontSize: 64, color: '#1890ff' }} />}
          description={
            <Space direction="vertical" size="small">
              <Text strong>Analytics Dashboard Coming Soon</Text>
              <Text type="secondary">
                This page will provide comprehensive analytics and insights into your Lassare usage.
              </Text>
              <Text type="secondary">Metrics & Visualizations:</Text>
              <ul style={{ textAlign: 'left', marginTop: 8 }}>
                <li>Request volume trends (daily, weekly, monthly)</li>
                <li>Approval rate, rejection rate, timeout rate</li>
                <li>Response time metrics (p50, p95, p99)</li>
                <li>Top projects and environments by request count</li>
                <li>API key usage and rate limiting stats</li>
                <li>Custom date range and filtering</li>
                <li>Export charts and data to CSV/PDF</li>
                <li>Anomaly detection and alerts</li>
              </ul>
            </Space>
          }
        >
          <Space style={{ marginTop: 16 }}>
            <Button type="primary" icon={<DownloadOutlined />} disabled>
              Export Report
            </Button>
            <Button disabled>Configure Alerts</Button>
          </Space>
        </Empty>
      </Card>
    </Space>
  );
}
