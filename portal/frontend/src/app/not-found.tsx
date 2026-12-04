'use client';

import React from 'react';
import { Button, Typography, Space } from 'antd';
import { HomeOutlined } from '@ant-design/icons';
import Link from 'next/link';
import { Logo } from '@/components/Logo';

const { Title, Text } = Typography;

export default function NotFound(): React.JSX.Element {
  // Feature 007: ASK_ONLY_MODE uses /ask/* paths
  const isAskOnlyMode = process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true';
  const dashboardPath = isAskOnlyMode ? '/ask/dashboard' : '/dashboard';

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        background: '#fafafa',
      }}
    >
      {/* Logo header */}
      <div style={{ padding: '24px 32px' }}>
        <Link href={dashboardPath}>
          <Logo variant="black" height={32} />
        </Link>
      </div>

      {/* Main content */}
      <div
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '24px',
        }}
      >
      <div style={{ textAlign: 'center', maxWidth: 480 }}>
        {/* Large 404 */}
        <div
          style={{
            fontSize: 120,
            fontWeight: 700,
            lineHeight: 1,
            background: 'linear-gradient(135deg, #1890ff 0%, #096dd9 100%)',
            WebkitBackgroundClip: 'text',
            WebkitTextFillColor: 'transparent',
            backgroundClip: 'text',
            marginBottom: 16,
          }}
        >
          404
        </div>

        {/* Terminal-style box */}
        <div
          style={{
            background: '#1f1f1f',
            borderRadius: 8,
            padding: 16,
            marginBottom: 24,
            textAlign: 'left',
            fontFamily: "'SF Mono', Monaco, 'Cascadia Code', 'Roboto Mono', Consolas, monospace",
            fontSize: 13,
          }}
        >
          {/* Terminal header */}
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              marginBottom: 12,
              paddingBottom: 12,
              borderBottom: '1px solid #333',
            }}
          >
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: '#ff5f56' }} />
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: '#ffbd2e' }} />
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: '#27ca40' }} />
            <span style={{ marginLeft: 8, color: '#888', fontSize: 11 }}>terminal</span>
          </div>
          {/* Terminal content */}
          <div style={{ color: '#888' }}>
            <span style={{ color: '#1890ff' }}>$</span> fetch page
          </div>
          <div style={{ color: '#ff6b6b', marginTop: 4 }}>Error: Route not found</div>
          <div style={{ color: '#888', marginTop: 4 }}>
            <span style={{ color: '#1890ff' }}>$</span>{' '}
            <span
              style={{
                animation: 'blink 1s step-end infinite',
              }}
            >
              _
            </span>
          </div>
        </div>

        <Space direction="vertical" size="middle">
          <Title level={3} style={{ margin: 0 }}>
            Page not found
          </Title>
          <Text type="secondary" style={{ fontSize: 16 }}>
            This page doesn't exist or has been moved.
          </Text>
          <Link href={dashboardPath}>
            <Button type="primary" size="large" icon={<HomeOutlined />}>
              Back to Dashboard
            </Button>
          </Link>
        </Space>
      </div>
      </div>

      <style jsx global>{`
        @keyframes blink {
          0%,
          50% {
            opacity: 1;
          }
          51%,
          100% {
            opacity: 0;
          }
        }
      `}</style>
    </div>
  );
}
