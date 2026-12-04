/**
 * Settings Page
 *
 * Main settings hub with links to all configuration pages.
 * Organized by: Company config, Integrations, Personal, Admin
 */

'use client';

import React from 'react';
import { Typography, Card, List, Space, Tag } from 'antd';
import {
  UserOutlined,
  LockOutlined,
  TeamOutlined,
  BellOutlined,
  SafetyOutlined,
  ClockCircleOutlined,
  KeyOutlined,
  ApiOutlined,
  HistoryOutlined,
  SettingOutlined,
  MailOutlined,
} from '@ant-design/icons';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/contexts/AuthContext';

const { Title, Text } = Typography;

export default function SettingsPage(): React.JSX.Element {
  const router = useRouter();
  const { isAdmin } = useAuth();
  const userIsAdmin = isAdmin();

  // Order matches sidebar menu
  const settingsCategories = [
    {
      icon: <UserOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Profile',
      description: 'Manage your personal information and preferences',
      path: '/profile',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <TeamOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Company',
      description: 'Company details and Slack integration',
      path: '/settings/company',
      adminOnly: false,
      adminEdit: true,
    },
    {
      icon: <MailOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Email',
      description: 'Configure custom email domains for approval notifications',
      path: '/settings/email',
      adminOnly: false,
      adminEdit: true,
    },
    {
      icon: <KeyOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'API Keys',
      description: 'Create and manage API keys for your integrations',
      path: '/settings/api-keys',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <ApiOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Webhooks',
      description: 'Configure webhook endpoints for real-time notifications',
      path: '/settings/webhooks',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <LockOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Security',
      description: 'Two-factor authentication and password settings',
      path: '/settings/security',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <ClockCircleOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Sessions',
      description: 'View active sessions and manage login history',
      path: '/settings/sessions',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <BellOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Notifications',
      description: 'Configure your notification preferences',
      path: '/settings/notifications',
      adminOnly: false,
      adminEdit: false,
    },
    {
      icon: <HistoryOutlined style={{ fontSize: 24, color: '#1890ff' }} />,
      title: 'Audit Log',
      description: 'View security events and configuration changes',
      path: '/settings/audit',
      adminOnly: false,
      adminEdit: false,
    },
  ];

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <div>
        <Title level={2}>
          <SettingOutlined style={{ marginRight: 8 }} />
          Settings
        </Title>
        <Text type="secondary">Manage your account, company, and application settings</Text>
      </div>

      <List
        grid={{ gutter: 16, xs: 1, sm: 1, md: 2, lg: 2, xl: 2, xxl: 3 }}
        dataSource={settingsCategories}
        renderItem={(item) => (
          <List.Item>
            <Card
              hoverable
              onClick={() => router.push(item.path)}
            >
              <Card.Meta
                avatar={item.icon}
                title={
                  <Space>
                    {item.title}
                    {item.adminEdit && !userIsAdmin && (
                      <Tag color="default" style={{ fontSize: 10 }}>
                        View only
                      </Tag>
                    )}
                  </Space>
                }
                description={item.description}
              />
            </Card>
          </List.Item>
        )}
      />
    </Space>
  );
}
