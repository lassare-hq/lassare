/**
 * Projects List Page
 *
 * Lists all projects with environment filtering.
 *
 * Features:
 * - Table view with environment filter
 * - Created By filter for admins
 * - Pinned projects (shown first)
 * - Empty state for new users
 * - Create project action
 * - Quick actions per project
 */

'use client';

import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { Card, Button, Table, Space, Tag, Typography, Empty, Tooltip, Select, Row, Col, App, Input } from 'antd';
import {
  PlusOutlined,
  SettingOutlined,
  DeleteOutlined,
  EyeOutlined,
  ProjectOutlined,
  FilterOutlined,
  PushpinOutlined,
  PushpinFilled,
  ExclamationCircleOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import CreateProjectModal from '@/components/projects/CreateProjectModal';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import { api } from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Title, Text } = Typography;

interface Project {
  projectId: string;
  projectName: string;
  environmentId: string;
  description?: string;
  totalRequests: number;
  activeRequests: number;
  createdAt: string;
  updatedAt: string;
  createdBy?: string;
}

export default function ProjectsPage(): React.JSX.Element | null {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, isAuthenticated, isLoading, isAdmin } = useAuth();
  const { formatDateTime } = useTimezone();
  const { message, modal } = App.useApp();

  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [environmentFilter, setEnvironmentFilter] = useState<string>('all');
  const [createdByFilter, setCreatedByFilter] = useState<string>('all');
  const [searchText, setSearchText] = useState<string>('');
  const [createModalVisible, setCreateModalVisible] = useState(false);
  const [pinnedProjectIds, setPinnedProjectIds] = useState<string[]>([]);
  const [togglingPin, setTogglingPin] = useState<string | null>(null);

  // Open create modal if ?create=true query param is present
  useEffect(() => {
    if (searchParams.get('create') === 'true') {
      setCreateModalVisible(true);
      // Remove the query param from URL without navigation
      router.replace('/projects', { scroll: false });
    }
  }, [searchParams, router]);

  // Fetch user preferences (pinned projects)
  useEffect(() => {
    const fetchPreferences = async () => {
      if (!isAuthenticated) return;
      try {
        const response = await api.get('/users/me/preferences');
        const prefs = response.data?.preferences || {};
        setPinnedProjectIds(prefs.pinnedProjectIds || []);
      } catch (error) {
        console.log('Failed to fetch preferences:', error);
      }
    };
    fetchPreferences();
  }, [isAuthenticated]);

  // Get unique creators for filter dropdown (admin only)
  const creatorOptions = useMemo(() => {
    const creators = new Set<string>();
    projects.forEach(p => {
      if (p.createdBy) creators.add(p.createdBy);
    });
    return Array.from(creators).sort();
  }, [projects]);

  // Filter and sort projects: pinned first, then by updatedAt
  const filteredProjects = useMemo(() => {
    let filtered = projects;

    // Apply search filter (by name or ID)
    if (searchText.trim()) {
      const searchLower = searchText.toLowerCase().trim();
      filtered = filtered.filter(p =>
        p.projectName.toLowerCase().includes(searchLower) ||
        p.projectId.toLowerCase().includes(searchLower)
      );
    }

    // Apply createdBy filter
    if (createdByFilter !== 'all') {
      filtered = filtered.filter(p => p.createdBy === createdByFilter);
    }

    // Sort: pinned projects first, then by updatedAt (most recent first)
    const pinnedSet = new Set(pinnedProjectIds);
    return [...filtered].sort((a, b) => {
      const aIsPinned = pinnedSet.has(a.projectId);
      const bIsPinned = pinnedSet.has(b.projectId);

      // Pinned projects come first
      if (aIsPinned && !bIsPinned) return -1;
      if (!aIsPinned && bIsPinned) return 1;

      // Within same category, sort by updatedAt (most recent first)
      return new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime();
    });
  }, [projects, searchText, createdByFilter, pinnedProjectIds]);

  // Redirect to signin if not authenticated
  React.useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [isLoading, isAuthenticated, router]);

  // Fetch projects
  useEffect(() => {
    if (isAuthenticated) {
      fetchProjects();
    }
  }, [isAuthenticated, environmentFilter]);

  const fetchProjects = async () => {
    setLoading(true);
    try {
      const response = await api.get('/projects', {
        params: environmentFilter !== 'all' ? { environmentId: environmentFilter } : {}
      });

      setProjects(response.data.projects || []);
    } catch (error: any) {
      console.error('Failed to fetch projects:', error);

      // If API not available (404) or network error, show empty state
      if (error.status === 404 || !error.status) {
        console.log('Projects API not yet available, showing empty state');
        setProjects([]);
      } else {
        message.error('Failed to load projects');
        setProjects([]);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (projectId: string) => {
    try {
      await api.delete(`/projects/${projectId}`);
      message.success('Project deleted successfully');
      await fetchProjects();
    } catch (error: any) {
      if (error.response?.status === 404) {
        message.error('Project not found');
      } else if (error.response?.status === 403) {
        message.error('You do not have permission to delete this project');
      } else {
        message.error('Failed to delete project');
      }
      console.error(error);
    }
  };

  const handleTogglePin = useCallback(async (projectId: string) => {
    setTogglingPin(projectId);
    try {
      const isPinned = pinnedProjectIds.includes(projectId);
      const newPinnedIds = isPinned
        ? pinnedProjectIds.filter(id => id !== projectId)
        : [...pinnedProjectIds, projectId];

      await api.put('/users/me/preferences', {
        preferences: { pinnedProjectIds: newPinnedIds },
      });

      setPinnedProjectIds(newPinnedIds);
      message.success(isPinned ? 'Project unpinned' : 'Project pinned');
    } catch (error) {
      console.error('Failed to toggle pin:', error);
      message.error('Failed to update pinned projects');
    } finally {
      setTogglingPin(null);
    }
  }, [pinnedProjectIds]);

  const columns: ColumnsType<Project> = [
    {
      title: 'Project',
      dataIndex: 'projectName',
      key: 'projectName',
      width: 280,
      filteredValue: null,
      filterDropdown: undefined,
      render: (name: string, record: Project) => {
        const isPinned = pinnedProjectIds.includes(record.projectId);
        return (
          <Space
            style={{ cursor: 'pointer' }}
            onClick={() => router.push(`/projects/${record.projectId}`)}
          >
            <ProjectOutlined style={{ fontSize: '16px', color: '#1890ff' }} />
            <Space direction="vertical" size={0}>
              <Space size={4}>
                <Text strong>{name}</Text>
                {isPinned && (
                  <PushpinFilled style={{ color: '#faad14', fontSize: '12px' }} />
                )}
              </Space>
              {record.description && (
                <Text type="secondary" style={{ fontSize: '12px' }}>
                  {record.description.length > 50 ? `${record.description.slice(0, 50)}...` : record.description}
                </Text>
              )}
              <Text type="secondary" style={{ fontSize: '11px' }}>
                {record.projectId}
              </Text>
            </Space>
          </Space>
        );
      },
    },
    {
      title: 'Environment',
      dataIndex: 'environmentId',
      key: 'environmentId',
      width: 140,
      render: (env: string) => (
        <EnvironmentBadge environmentId={env as any} />
      ),
    },
    {
      title: 'Pending',
      key: 'pending',
      width: 100,
      render: (_, record: Project) => (
        record.activeRequests > 0 ? (
          <Tag color="orange">{record.activeRequests} pending</Tag>
        ) : (
          <Text type="secondary">—</Text>
        )
      ),
    },
    {
      title: 'Last Updated',
      dataIndex: 'updatedAt',
      key: 'updatedAt',
      width: 200,
      render: (date: string) => (
        <Text type="secondary" style={{ fontSize: '12px' }}>
          {formatDateTime(date)}
        </Text>
      ),
    },
    // Only show Created By column for admins
    ...(isAdmin() ? [{
      title: 'Created By',
      dataIndex: 'createdBy',
      key: 'createdBy',
      width: 180,
      render: (email: string | undefined) => (
        <Text type="secondary" style={{ fontSize: '13px' }}>
          {email || '—'}
        </Text>
      ),
    }] : []),
    {
      title: 'Actions',
      key: 'actions',
      width: 160,
      render: (_, record: Project) => {
        const isPinned = pinnedProjectIds.includes(record.projectId);
        return (
          <Space size="small">
            <Tooltip title={isPinned ? 'Unpin project' : 'Pin project'}>
              <Button
                type="text"
                icon={isPinned ? <PushpinFilled style={{ color: '#faad14' }} /> : <PushpinOutlined />}
                loading={togglingPin === record.projectId}
                onClick={() => handleTogglePin(record.projectId)}
              />
            </Tooltip>
            <Tooltip title="View Details">
              <Button
                type="text"
                icon={<EyeOutlined />}
                onClick={() => router.push(`/projects/${record.projectId}`)}
              />
            </Tooltip>
            <Tooltip title="Settings">
              <Button
                type="text"
                icon={<SettingOutlined />}
                onClick={() => router.push(`/projects/${record.projectId}/settings`)}
              />
            </Tooltip>
            <Tooltip title="Delete">
              <Button
                type="text"
                danger
                icon={<DeleteOutlined />}
                onClick={() => {
                  modal.confirm({
                    title: 'Delete Project',
                    icon: <ExclamationCircleOutlined />,
                    content: (
                      <Space direction="vertical">
                        <Text>
                          Are you sure you want to delete <strong>{record.projectName}</strong>?
                        </Text>
                        <Text type="danger">This action cannot be undone.</Text>
                      </Space>
                    ),
                    okText: 'Delete Project',
                    okButtonProps: { danger: true },
                    cancelText: 'Cancel',
                    onOk: () => handleDelete(record.projectId),
                  });
                }}
              />
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  if (isLoading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Text>Loading...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Page Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <ProjectOutlined /> Projects
          </Title>
          <Text type="secondary">Manage your approval workflow projects across environments</Text>
        </div>
        <Button
          type="primary"
          icon={<PlusOutlined />}
          size="large"
          onClick={() => setCreateModalVisible(true)}
        >
          Create Project
        </Button>
      </div>

        {/* Filters */}
        <Card size="small">
          <Row gutter={16} align="middle">
            <Col>
              <Space>
                <FilterOutlined />
                <Text type="secondary">Filters:</Text>
              </Space>
            </Col>
            <Col>
              <Input
                placeholder="Search by name or ID..."
                prefix={<SearchOutlined />}
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                style={{ width: 220 }}
                allowClear
              />
            </Col>
            <Col>
              <Space>
                <Text>Environment:</Text>
                <Select
                  value={environmentFilter}
                  onChange={setEnvironmentFilter}
                  style={{ width: 150 }}
                  size="middle"
                >
                  <Select.Option value="all">All</Select.Option>
                  <Select.Option value="staging">Staging</Select.Option>
                  <Select.Option value="production">Production</Select.Option>
                </Select>
              </Space>
            </Col>
            {isAdmin() && creatorOptions.length > 0 && (
              <Col>
                <Space>
                  <Text>Created By:</Text>
                  <Select
                    value={createdByFilter}
                    onChange={setCreatedByFilter}
                    style={{ width: 200 }}
                    size="middle"
                  >
                    <Select.Option value="all">All Users</Select.Option>
                    {creatorOptions.map(email => (
                      <Select.Option key={email} value={email}>{email}</Select.Option>
                    ))}
                  </Select>
                </Space>
              </Col>
            )}
          </Row>
        </Card>

        {/* Projects Table */}
        <Card>
          <Table
            columns={columns}
            dataSource={filteredProjects}
            rowKey="projectId"
            loading={loading}
            pagination={{
              defaultPageSize: 10,
              showSizeChanger: true,
              pageSizeOptions: ['10', '25', '50', '100'],
              showTotal: total => `${total} project${total !== 1 ? 's' : ''}`,
            }}
            locale={{
              emptyText: (
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    <Space direction="vertical">
                      <Text>No projects yet</Text>
                      <Text type="secondary">
                        Create your first project to start managing approval workflows
                      </Text>
                      <Button
                        type="primary"
                        icon={<PlusOutlined />}
                        onClick={() => setCreateModalVisible(true)}
                      >
                        Create Project
                      </Button>
                    </Space>
                  }
                />
              ),
            }}
          />
      </Card>

      {/* Create Project Modal */}
      <CreateProjectModal
        visible={createModalVisible}
        onClose={() => setCreateModalVisible(false)}
        onSuccess={() => {
          setCreateModalVisible(false);
          fetchProjects();
        }}
      />
    </Space>
  );
}
