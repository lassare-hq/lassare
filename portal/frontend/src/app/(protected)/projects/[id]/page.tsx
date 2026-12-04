/**
 * Project Details Page
 *
 * Shows project overview with statistics and quick access links.
 *
 * Features:
 * - Project metadata with environment tag
 * - Dashboard-style request statistics
 * - Quick access links to sub-pages
 * - Clean project info layout
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { useRouter, useParams } from 'next/navigation';
import {
  Card,
  Button,
  Typography,
  Space,
  Statistic,
  Row,
  Col,
  Tag,
  Spin,
  App,
  Tooltip,
  Divider,
} from 'antd';
import {
  SettingOutlined,
  ApiOutlined,
  AuditOutlined,
  ClockCircleOutlined,
  HistoryOutlined,
  FileProtectOutlined,
  ProjectOutlined,
  CheckCircleOutlined,
  WarningOutlined,
  CopyOutlined,
  CalendarOutlined,
  UserOutlined,
  ExperimentOutlined,
  RocketOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import { useTimezone } from '@/hooks/useTimezone';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
  description?: string;
  totalRequests: number;
  activeRequests: number;
  config: Record<string, any>;
  createdAt: string;
  updatedAt: string;
  createdBy?: string;
}

interface ProjectStats {
  pendingApprovals: number;
  requestsToday: number;
  approvalRate7d: number;
  webhookHealth: 'ok' | 'warning' | 'error';
  webhookFailures24h: number;
}

export default function ProjectDetailsPage(): React.JSX.Element | null {
  const router = useRouter();
  const params = useParams();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { message } = App.useApp();
  const { setItems: setBreadcrumbs } = useBreadcrumb();
  const { formatDateTime } = useTimezone();

  const [project, setProject] = useState<Project | null>(null);
  const [stats, setStats] = useState<ProjectStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingStats, setLoadingStats] = useState(true);

  const projectId = params?.id as string;

  // Redirect to signin if not authenticated
  React.useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch project details
  useEffect(() => {
    if (isAuthenticated && projectId) {
      fetchProjectDetails();
      fetchProjectStats();
    }
  }, [isAuthenticated, projectId]);

  // Set breadcrumbs when project is loaded
  useEffect(() => {
    if (project) {
      setBreadcrumbs([
        { title: 'Projects', href: '/projects' },
        { title: project.projectName },
      ]);
    }
  }, [project, setBreadcrumbs]);

  const fetchProjectDetails = async () => {
    setLoading(true);
    try {
      const response = await api.get(`/projects/${projectId}`);
      const projectData = response.data;

      setProject({
        projectId: projectData.project_id || projectData.projectId,
        projectName: projectData.project_name || projectData.projectName,
        environmentId: projectData.environment_id || projectData.environmentId,
        description: projectData.description,
        totalRequests: projectData.total_requests || projectData.totalRequests || 0,
        activeRequests: projectData.active_requests || projectData.activeRequests || 0,
        config: projectData.config || {},
        createdAt: projectData.created_at || projectData.createdAt,
        updatedAt: projectData.updated_at || projectData.updatedAt,
        createdBy: projectData.created_by || projectData.createdBy,
      });
    } catch (error) {
      message.error('Failed to load project details');
      console.error(error);
    } finally {
      setLoading(false);
    }
  };

  const fetchProjectStats = async () => {
    setLoadingStats(true);
    try {
      const response = await api.get<{ stats: ProjectStats }>(`/projects/${projectId}/stats`);
      setStats(response.data.stats || response.data);
    } catch (error) {
      console.log('Failed to fetch project stats:', error);
      // Set defaults if endpoint doesn't exist yet
      setStats({
        pendingApprovals: 0,
        requestsToday: 0,
        approvalRate7d: 0,
        webhookHealth: 'ok',
        webhookFailures24h: 0,
      });
    } finally {
      setLoadingStats(false);
    }
  };

  // Get webhook health icon and color
  const getWebhookHealthDisplay = (health: string, failures: number) => {
    switch (health) {
      case 'ok':
        return {
          icon: <CheckCircleOutlined />,
          color: '#52c41a',
          text: 'Healthy',
        };
      case 'warning':
        return {
          icon: <WarningOutlined />,
          color: '#faad14',
          text: `${failures} failures`,
        };
      case 'error':
        return {
          icon: <WarningOutlined />,
          color: '#ff4d4f',
          text: `${failures} failures`,
        };
      default:
        return {
          icon: <CheckCircleOutlined />,
          color: '#52c41a',
          text: 'Healthy',
        };
    }
  };

  if (authLoading || loading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!user || !project) {
    return null;
  }

  // Quick access card for navigation (styled to match Settings page)
  const QuickAccessCard = ({
    title,
    description,
    icon,
    href,
  }: {
    title: string;
    description: string;
    icon: React.ReactNode;
    href: string;
  }) => (
    <Card
      hoverable
      onClick={() => router.push(href)}
    >
      <Card.Meta
        avatar={<div style={{ fontSize: 24, color: '#1890ff' }}>{icon}</div>}
        title={title}
        description={description}
      />
    </Card>
  );

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: 0 }}>
            <ProjectOutlined style={{ marginRight: 8 }} /> {project.projectName}
          </Title>
          {project.description && (
            <Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>
              {project.description}
            </Paragraph>
          )}
        </div>
        <Button
          type="primary"
          icon={<SettingOutlined />}
          size="large"
          onClick={() => router.push(`/projects/${projectId}/settings`)}
        >
          Settings
        </Button>
      </div>

      {/* Statistics - Dashboard Style */}
      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} md={8}>
          <Card loading={loadingStats}>
            <Statistic
              title={
                <Tooltip title="Approval requests waiting for a decision">
                  <span>Pending Approvals</span>
                </Tooltip>
              }
              value={stats?.pendingApprovals ?? 0}
              prefix={<ClockCircleOutlined />}
              valueStyle={{
                color: (stats?.pendingApprovals ?? 0) > 0 ? '#faad14' : undefined,
              }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={8}>
          <Card loading={loadingStats}>
            <Statistic
              title="Requests Today"
              value={stats?.requestsToday ?? 0}
              prefix={<AuditOutlined />}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={8}>
          <Card loading={loadingStats}>
            <Statistic
              title={
                <Tooltip title="Percentage of requests approved (last 7 days)">
                  <span>Approval Rate (7d)</span>
                </Tooltip>
              }
              value={stats?.approvalRate7d ?? 0}
              suffix="%"
              prefix={<CheckCircleOutlined />}
              valueStyle={{
                color: (stats?.approvalRate7d ?? 0) >= 90 ? '#52c41a' : undefined,
              }}
            />
          </Card>
        </Col>
      </Row>

      {/* Quick Access */}
      <Card title="Quick Access">
        <Row gutter={[16, 16]}>
          <Col xs={24} sm={12} md={8}>
            <QuickAccessCard
              title="Policies"
              description="Configure approval rules"
              icon={<FileProtectOutlined />}
              href={`/projects/${projectId}/policies`}
            />
          </Col>
          <Col xs={24} sm={12} md={8}>
            <QuickAccessCard
              title="Activity Log"
              description="View recent events"
              icon={<HistoryOutlined />}
              href={`/projects/${projectId}/activity`}
            />
          </Col>
          <Col xs={24} sm={12} md={8}>
            <QuickAccessCard
              title="Test Flow"
              description="Test approval workflow"
              icon={<ExperimentOutlined />}
              href={`/projects/${projectId}/integrations`}
            />
          </Col>
        </Row>
      </Card>

      {/* Project Information - Clean Layout */}
      <Card title="Project Details">
        <Row gutter={[48, 24]}>
          {/* Left Column - IDs and Environment */}
          <Col xs={24} md={12}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              {/* Project ID */}
              <div>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Project ID
                </Text>
                <div style={{ marginTop: 4 }}>
                  <Text
                    copyable={{ text: project.projectId, icon: <CopyOutlined style={{ color: '#8c8c8c' }} /> }}
                    style={{ fontFamily: 'monospace', fontSize: '13px' }}
                  >
                    {project.projectId}
                  </Text>
                </div>
              </div>

              {/* Environment */}
              <div>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Environment
                </Text>
                <div style={{ marginTop: 4 }}>
                  <EnvironmentBadge environmentId={project.environmentId as any} />
                </div>
              </div>
            </Space>
          </Col>

          {/* Right Column - Dates and Creator */}
          <Col xs={24} md={12}>
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              {/* Created */}
              <div>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Created
                </Text>
                <div style={{ marginTop: 4, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <CalendarOutlined style={{ color: '#8c8c8c' }} />
                  <Text>{formatDateTime(project.createdAt, false)}</Text>
                  {project.createdBy && (
                    <>
                      <Divider type="vertical" />
                      <UserOutlined style={{ color: '#8c8c8c' }} />
                      <Text>{project.createdBy}</Text>
                    </>
                  )}
                </div>
              </div>

              {/* Last Updated */}
              <div>
                <Text type="secondary" style={{ fontSize: '12px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  Last Updated
                </Text>
                <div style={{ marginTop: 4, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <CalendarOutlined style={{ color: '#8c8c8c' }} />
                  <Text>{formatDateTime(project.updatedAt, false)}</Text>
                </div>
              </div>
            </Space>
          </Col>
        </Row>
      </Card>
    </Space>
  );
}
