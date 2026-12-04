'use client';

/**
 * Admin Docs Layout Component
 *
 * Create admin docs navigation.
 *
 * Provides sidebar navigation for admin documentation pages.
 * Lists available docs from the manifest with active state highlighting.
 *
 * Features:
 * - Sidebar navigation with doc links
 * - Active page highlighting
 * - Collapsible sidebar on mobile
 * - Quick search (future enhancement)
 */

import React from 'react';
import { useRouter } from 'next/navigation';
import { Layout, Menu, Typography, Space, Tag } from 'antd';
import type { MenuProps } from 'antd';
import {
  BookOutlined,
  FileTextOutlined,
  SettingOutlined,
} from '@ant-design/icons';

const { Sider, Content } = Layout;
const { Title, Text } = Typography;

// Docs manifest - should match the page manifest
const DOCS_ITEMS: Array<{
  key: string;
  title: string;
  description: string;
  icon: React.ReactNode;
  category: string;
}> = [
  {
    key: 'admin-portal',
    title: 'Admin Guide',
    description: 'Complete guide for admin operations',
    icon: <SettingOutlined />,
    category: 'Operations',
  },
];

interface DocsLayoutProps {
  children: React.ReactNode;
  activeKey?: string;
}

export const DocsLayout: React.FC<DocsLayoutProps> = ({ children, activeKey }) => {
  const router = useRouter();

  // Group docs by category
  const categories = DOCS_ITEMS.reduce((acc, item) => {
    if (!acc[item.category]) {
      acc[item.category] = [];
    }
    acc[item.category].push(item);
    return acc;
  }, {} as Record<string, typeof DOCS_ITEMS>);

  // Build menu items grouped by category
  const menuItems: MenuProps['items'] = Object.entries(categories).map(([category, items]) => ({
    key: category,
    type: 'group' as const,
    label: (
      <Text type="secondary" style={{ fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
        {category}
      </Text>
    ),
    children: items.map(item => ({
      key: item.key,
      icon: item.icon,
      label: item.title,
      onClick: () => router.push(`/admin/docs/${item.key}`),
    })),
  }));

  return (
    <Layout style={{ minHeight: 'calc(100vh - 200px)', background: 'transparent' }}>
      {/* Docs Sidebar */}
      <Sider
        width={280}
        style={{
          background: '#fff',
          borderRadius: '8px',
          marginRight: '16px',
          padding: '16px 0',
        }}
      >
        {/* Sidebar Header */}
        <div style={{ padding: '0 12px 12px', borderBottom: '1px solid #f0f0f0' }}>
          <Space size={8}>
            <BookOutlined style={{ fontSize: '16px', color: '#1890ff' }} />
            <Text strong style={{ fontSize: '14px' }}>Admin Docs</Text>
          </Space>
          <div style={{ marginTop: '4px' }}>
            <Text type="secondary" style={{ fontSize: '11px' }}>
              Operations guides and references
            </Text>
          </div>
        </div>

        {/* Navigation Menu */}
        <Menu
          mode="inline"
          selectedKeys={activeKey ? [activeKey] : []}
          items={menuItems}
          style={{
            border: 'none',
            marginTop: '8px',
          }}
        />

        {/* Footer info */}
        <div style={{ padding: '16px', borderTop: '1px solid #f0f0f0', marginTop: 'auto' }}>
          <Space direction="vertical" size={4}>
            <Text type="secondary" style={{ fontSize: '11px' }}>
              Need help? Contact engineering.
            </Text>
            <Tag color="blue" style={{ margin: 0 }}>
              <FileTextOutlined /> {DOCS_ITEMS.length} docs available
            </Tag>
          </Space>
        </div>
      </Sider>

      {/* Main Content */}
      <Content style={{ background: 'transparent' }}>
        {children}
      </Content>
    </Layout>
  );
};

export default DocsLayout;
