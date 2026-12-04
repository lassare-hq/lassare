/**
 * Empty Usage State Component
 *
 * Displays empty state when there is no usage data.
 *
 * Features:
 * - Friendly illustration/icon
 * - Call-to-action to start using the API
 * - Link to quickstart documentation
 * - Refresh button
 */

'use client';

import React from 'react';
import { Card, Empty, Button, Space, Typography } from 'antd';
import { ApiOutlined, ReloadOutlined, RocketOutlined, BookOutlined } from '@ant-design/icons';
import { useRouter } from 'next/navigation';

const { Title, Text, Paragraph } = Typography;

interface EmptyUsageStateProps {
  onRefresh?: () => void;
}

export default function EmptyUsageState({ onRefresh }: EmptyUsageStateProps): React.JSX.Element {
  const router = useRouter();

  return (
    <Card>
      <Empty
        image={
          <ApiOutlined
            style={{
              fontSize: '120px',
              color: '#d9d9d9',
            }}
          />
        }
        imageStyle={{
          height: 140,
        }}
        description={
          <Space direction="vertical" size="middle" style={{ marginTop: '24px' }}>
            <Title level={3} style={{ margin: 0 }}>
              No Usage Data Yet
            </Title>
            <Paragraph type="secondary" style={{ maxWidth: '500px', margin: '0 auto' }}>
              Start using the Lassare API to see your usage statistics here. Make your first API
              request to track daily and monthly usage metrics.
            </Paragraph>
          </Space>
        }
      >
        <Space direction="vertical" size="middle" style={{ marginTop: '32px' }}>
          <Space>
            <Button
              type="primary"
              size="large"
              icon={<RocketOutlined />}
              onClick={() => router.push('/projects')}
            >
              View Your Projects
            </Button>
            <Button
              size="large"
              icon={<BookOutlined />}
              onClick={() => window.open('https://docs.lassare.com/quickstart', '_blank')}
            >
              Read Quickstart Guide
            </Button>
          </Space>

          {onRefresh && (
            <Button
              type="text"
              icon={<ReloadOutlined />}
              onClick={onRefresh}
              style={{ marginTop: '16px' }}
            >
              Refresh Data
            </Button>
          )}
        </Space>

        {/* Getting Started Tips */}
        <Card
          size="small"
          style={{
            marginTop: '48px',
            maxWidth: '600px',
            marginLeft: 'auto',
            marginRight: 'auto',
            background: '#f5f5f5',
          }}
        >
          <Space direction="vertical" size="small" style={{ width: '100%' }}>
            <Text strong>Getting Started</Text>
            <ul style={{ margin: '8px 0', paddingLeft: '20px' }}>
              <li>
                <Text type="secondary">Create a project and get your API key</Text>
              </li>
              <li>
                <Text type="secondary">Install the Lassare SDK (Python or JavaScript)</Text>
              </li>
              <li>
                <Text type="secondary">Make your first pause_for_human() call</Text>
              </li>
              <li>
                <Text type="secondary">View usage statistics here</Text>
              </li>
            </ul>
          </Space>
        </Card>
      </Empty>
    </Card>
  );
}
