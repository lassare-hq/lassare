'use client';

/**
 * Admin Dashboard Page
 *
 * Overview page for Lassare admin staff showing key metrics and system health.
 *
 * Features:
 * - Total companies, users, active webhooks
 * - Recent activity feed
 * - System health indicators
 * - Quick actions/shortcuts
 *
 * Note: Admin interface is English-only for internal staff (no i18n needed)
 */

// Force dynamic rendering (no static generation)
export const dynamic = 'force-dynamic';

import React, { useEffect, useState } from 'react';
import { App, Card, Row, Col, Statistic, Table, Tag, Space, Button, Alert, Spin, Empty } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  TeamOutlined,
  UserOutlined,
  ApiOutlined,
  WarningOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import Link from 'next/link';
import { formatAdminDateTime } from '@/utils/admin-format';
import { adminApi } from '@/services/admin-api-client';
interface DashboardStats {
  totalCompanies: number;
  totalUsers: number;
  activeWebhooks: number;
}

interface RecentActivity {
  id: string;
  timestamp: string;
  action_type: string;
  action: string;
  company: string;
  company_id: string | null;
  admin_email: string | null;
  status: 'success' | 'warning' | 'error';
}

// Pending closure interface
interface PendingClosure {
  companyId: string;
  companyName: string;
  closureRequestedAt: string;
  closureEffectiveAt: string;
  daysUntilDeletion: number;
  requestedByEmail: string;
  userCount: number;
}

export default function AdminDashboardPage() {
  const { message } = App.useApp();
  const [loading, setLoading] = useState(true);
  const [stats, setStats] = useState<DashboardStats>({
    totalCompanies: 0,
    totalUsers: 0,
    activeWebhooks: 0,
  });
  const [recentActivity, setRecentActivity] = useState<RecentActivity[]>([]);
  // Pending closures state
  const [pendingClosures, setPendingClosures] = useState<PendingClosure[]>([]);
  const [closuresLoading, setClosuresLoading] = useState(true);

  useEffect(() => {
    fetchDashboardData();
    fetchPendingClosures();
  }, []);

  // Fetch pending closures
  const fetchPendingClosures = async () => {
    setClosuresLoading(true);
    try {
      const response = await adminApi.get('/admin/companies/pending-closures');
      setPendingClosures(response.data.closures || []);
    } catch (error: any) {
      console.error('Failed to fetch pending closures:', error);
      // Don't show error - just set empty list
      setPendingClosures([]);
    } finally {
      setClosuresLoading(false);
    }
  };

  const fetchDashboardData = async () => {
    setLoading(true);
    try {
      // Fetch dashboard stats using adminApi
      const statsResponse = await adminApi.get('/admin/dashboard/stats');
      setStats({
        totalCompanies: statsResponse.data.total_companies,
        totalUsers: statsResponse.data.total_users,
        activeWebhooks: statsResponse.data.active_webhooks,
      });

      // Fetch recent activity using adminApi
      const activityResponse = await adminApi.get('/admin/dashboard/activity');
      setRecentActivity(activityResponse.data.activities || []);

    } catch (error: any) {
      console.error('Failed to fetch dashboard data:', error);
      message.error('Failed to load dashboard data. Please try again.');

      // Set empty state on error
      setStats({
        totalCompanies: 0,
        totalUsers: 0,
        activeWebhooks: 0,
      });
      setRecentActivity([]);
    } finally {
      setLoading(false);
    }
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

  const activityColumns: ColumnsType<RecentActivity> = [
    {
      title: 'Time',
      dataIndex: 'timestamp',
      key: 'timestamp',
      width: 180,
      render: (timestamp: string) => (
        <span style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>
          {formatAdminDateTime(timestamp)}
        </span>
      ),
    },
    {
      title: 'Action',
      dataIndex: 'action_type',
      key: 'action_type',
      width: 220,
      render: (actionType: string) => (
        <Tag color={getActionTypeColor(actionType)}>
          {actionType.replace(/_/g, ' ').toUpperCase()}
        </Tag>
      ),
    },
    {
      title: 'Company',
      dataIndex: 'company',
      key: 'company',
      width: 150,
      ellipsis: true,
      render: (name: string, record: RecentActivity) =>
        record.company_id ? (
          <Link href={`/admin/companies/${record.company_id}`} style={{ color: '#1890ff' }}>
            {name}
          </Link>
        ) : (
          name
        ),
    },
    {
      title: 'Admin',
      dataIndex: 'admin_email',
      key: 'admin_email',
      width: 240,
      ellipsis: true,
      render: (email: string | null) => email || '-',
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (status: string) => {
        const config = {
          success: { color: 'green', icon: <CheckCircleOutlined /> },
          warning: { color: 'orange', icon: <ClockCircleOutlined /> },
          error: { color: 'red', icon: <WarningOutlined /> },
        }[status] || { color: 'default', icon: null };

        return (
          <Tag color={config.color} icon={config.icon}>
            {status.toUpperCase()}
          </Tag>
        );
      },
    },
  ];

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
        {/* Page Header */}
        <div style={{ marginBottom: '24px' }}>
          <h1>Dashboard</h1>
          <p style={{ color: '#666' }}>System overview and recent activity</p>
        </div>

        {/* Statistics Cards */}
        <Row gutter={16}>
          <Col xs={24} sm={12} lg={6}>
            <Card>
              <Statistic
                title="Total Companies"
                value={stats.totalCompanies}
                prefix={<TeamOutlined />}
                loading={loading}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Card>
              <Statistic
                title="Total Users"
                value={stats.totalUsers}
                prefix={<UserOutlined />}
                loading={loading}
              />
            </Card>
          </Col>
          <Col xs={24} sm={12} lg={6}>
            <Card>
              <Statistic
                title="Active Webhooks"
                value={stats.activeWebhooks}
                prefix={<ApiOutlined />}
                loading={loading}
                valueStyle={{ color: '#52c41a' }}
              />
            </Card>
          </Col>
        </Row>

        {/* Pending Closures Alert */}
        {pendingClosures.length > 0 && (
          <Alert
            message={
              <Space>
                <DeleteOutlined />
                <span>{pendingClosures.length} pending account closure{pendingClosures.length !== 1 ? 's' : ''}</span>
              </Space>
            }
            description={
              <div style={{ marginTop: 8 }}>
                <Table
                  dataSource={pendingClosures.slice(0, 5)}
                  rowKey="companyId"
                  size="small"
                  pagination={false}
                  columns={[
                    {
                      title: 'Company',
                      dataIndex: 'companyName',
                      key: 'companyName',
                      render: (name: string, record: PendingClosure) => (
                        <Link href={`/admin/companies/${record.companyId}`}>{name}</Link>
                      ),
                    },
                    {
                      title: 'Days Left',
                      dataIndex: 'daysUntilDeletion',
                      key: 'daysUntilDeletion',
                      width: 100,
                      render: (days: number) => (
                        <Tag color={days <= 7 ? 'red' : days <= 14 ? 'orange' : 'default'}>
                          {days} day{days !== 1 ? 's' : ''}
                        </Tag>
                      ),
                    },
                    {
                      title: 'Requested By',
                      dataIndex: 'requestedByEmail',
                      key: 'requestedByEmail',
                      ellipsis: true,
                      render: (email: string) => {
                        const isAdmin = email?.toLowerCase().startsWith('admin:');
                        if (isAdmin) {
                          return <Tag color="blue">{email}</Tag>;
                        }
                        return <span>{email}</span>;
                      },
                    },
                  ]}
                />
                {pendingClosures.length > 5 && (
                  <div style={{ textAlign: 'center', marginTop: 8 }}>
                    <Link href="/admin/companies?status=pending_closure">
                      View all {pendingClosures.length} pending closures
                    </Link>
                  </div>
                )}
              </div>
            }
            type="warning"
            showIcon
            icon={<WarningOutlined />}
          />
        )}

        {/* Recent Activity */}
        <Card title="Recent Activity" extra={<Button type="link" href="/admin/audit-log">View All</Button>}>
          {loading ? (
            <div style={{ textAlign: 'center', padding: '40px' }}>
              <Spin size="large" />
            </div>
          ) : (
            <Table
              columns={activityColumns}
              dataSource={recentActivity}
              rowKey="id"
              pagination={false}
              size="small"
              locale={{
                emptyText: (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description="No recent admin activity"
                  />
                ),
              }}
            />
          )}
        </Card>

        {/* Quick Actions */}
        <Card title="Quick Actions">
          <Space size="middle" wrap>
            <Button type="primary" href="/admin/companies">
              Manage Companies
            </Button>
            <Button href="/admin/audit-log">
              View Audit Log
            </Button>
          </Space>
        </Card>
      </Space>
  );
}
