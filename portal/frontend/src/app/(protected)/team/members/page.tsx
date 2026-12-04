/**
 * Team Members Page
 *
 * Shows all team members with role management and invitations.
 *
 * Features:
 * - Team members table with roles and environment access
 * - Empty state for first member
 * - Invite member button (admin only)
 * - Role badge display
 * - Edit/remove actions (admin only)
 * - ARIA labels for accessibility
 */

'use client';

import React, { useState, useEffect } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  Card,
  Button,
  Typography,
  Space,
  Table,
  Tag,
  Empty,
  Spin,
  Tooltip,
  Popconfirm,
  Modal,
  Form,
  Select,
  Tabs,
  App,
} from 'antd';
import {
  PlusOutlined,
  UserOutlined,
  EditOutlined,
  DeleteOutlined,
  CrownOutlined,
  CodeOutlined,
  MailOutlined,
  ExperimentOutlined,
  RocketOutlined,
  RobotOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import { useBreadcrumb } from '@/app/(protected)/layout';
import InviteMemberModal from '@/components/team/InviteMemberModal';
import PendingInvitations from '@/components/team/PendingInvitations';
import RoleBadge from '@/components/team/RoleBadge';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Title, Text, Paragraph } = Typography;
const { TabPane } = Tabs;

interface TeamMember {
  userId: string;
  email: string;
  name?: string;
  role: 'admin' | 'developer' | 'coder';
  environmentAccess: string[];
  createdAt: string;
  lastLoginAt?: string;
}

const ENVIRONMENT_OPTIONS = [
  { value: 'staging', label: 'Staging', icon: <ExperimentOutlined style={{ color: '#1890ff' }} /> },
  { value: 'production', label: 'Production', icon: <RocketOutlined style={{ color: '#ff4d4f' }} /> },
];

export default function TeamMembersPage(): React.JSX.Element | null {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { message } = App.useApp();
  const { setItems: setBreadcrumbs } = useBreadcrumb();
  const { formatDateTime } = useTimezone();

  const [members, setMembers] = useState<TeamMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [editingMember, setEditingMember] = useState<TeamMember | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [pendingInvitationsCount, setPendingInvitationsCount] = useState(0);
  const [invitationTrigger, setInvitationTrigger] = useState(0);
  const [activeTab, setActiveTab] = useState<string>('members');

  // Sync activeTab with URL search params on mount and navigation
  // Note: useSearchParams can be empty on initial render without Suspense,
  // so we also check window.location as fallback
  useEffect(() => {
    // First, try to get tab from Next.js searchParams
    let tabFromUrl = searchParams.get('tab');

    // Fallback: check URL directly (handles initial client-side navigation)
    if (!tabFromUrl && typeof window !== 'undefined') {
      const urlParams = new URLSearchParams(window.location.search);
      tabFromUrl = urlParams.get('tab');
    }

    if (tabFromUrl && (tabFromUrl === 'members' || tabFromUrl === 'invitations')) {
      setActiveTab(tabFromUrl);
    }
  }, [searchParams]);

  const [editForm] = Form.useForm();

  const isAdmin = user?.role === 'admin';

  // Set breadcrumbs
  useEffect(() => {
    setBreadcrumbs([{ title: 'Team' }]);
  }, [setBreadcrumbs]);

  // Redirect to signin if not authenticated
  React.useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.push('/auth/signin');
    }
  }, [authLoading, isAuthenticated, router]);

  // Fetch team members
  useEffect(() => {
    if (isAuthenticated) {
      fetchMembers();
    }
  }, [isAuthenticated]);

  // Fetch pending invitations count (for tab badge)
  // This runs on load and when invitationTrigger changes (after sending invite)
  useEffect(() => {
    if (isAuthenticated && isAdmin) {
      fetchPendingInvitationsCount();
    }
  }, [isAuthenticated, isAdmin, invitationTrigger]);

  const fetchPendingInvitationsCount = async () => {
    try {
      const response = await api.get<{ invitations: any[]; total: number }>(
        '/team/invitations',
        { params: { status: 'pending' } }
      );
      setPendingInvitationsCount(response.data.invitations.length);
    } catch (error) {
      console.error('Failed to fetch pending invitations count:', error);
    }
  };

  const fetchMembers = async () => {
    setLoading(true);
    try {
      const response = await api.get<{ members: TeamMember[]; total: number }>('/team/members');
      setMembers(response.data.members);
    } catch (error: any) {
      message.error(error.message || 'Failed to load team members');
      console.error('Failed to load team members:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleEditMember = (member: TeamMember) => {
    setEditingMember(member);
    editForm.setFieldsValue({
      role: member.role,
      // Admins always have access to all environments
      environmentAccess: member.role === 'admin'
        ? ['staging', 'production']
        : member.environmentAccess,
    });
    setIsEditModalOpen(true);
  };

  const handleUpdateMember = async (values: any) => {
    if (!editingMember) return;

    setUpdating(true);
    try {
      await api.put(`/team/members/${editingMember.userId}`, {
        role: values.role,
        environmentAccess: values.environmentAccess,
      });

      message.success('Team member updated successfully');
      setIsEditModalOpen(false);
      fetchMembers();
    } catch (error: any) {
      message.error(error.message || 'Failed to update team member');
      console.error('Failed to update team member:', error);
    } finally {
      setUpdating(false);
    }
  };

  const handleRemoveMember = async (userId: string, email: string) => {
    setDeleting(userId);
    try {
      await api.delete(`/team/members/${userId}`);
      message.success(`Removed ${email} from team`);
      fetchMembers();
    } catch (error: any) {
      if (error.error === 'last_admin') {
        message.error('Cannot remove last admin from company');
      } else {
        message.error(error.message || 'Failed to remove team member');
      }
      console.error('Failed to remove team member:', error);
    } finally {
      setDeleting(null);
    }
  };

  const handleInvitationSent = () => {
    setIsInviteModalOpen(false);
    // Trigger refetch of pending invitations (message already shown by modal)
    setInvitationTrigger(prev => prev + 1);
  };

  // Table columns
  const columns: ColumnsType<TeamMember> = [
    {
      title: 'Member',
      key: 'member',
      width: 280,
      render: (_, record: TeamMember) => (
        <Space>
          <UserOutlined style={{ fontSize: '16px', color: '#1890ff' }} />
          <Space direction="vertical" size={0}>
            <Space size={4}>
              <Text strong>{record.name || record.email}</Text>
              {record.userId === user?.userId && (
                <Tag color="blue" style={{ fontSize: '11px' }}>
                  You
                </Tag>
              )}
            </Space>
            {record.name && (
              <Text type="secondary" style={{ fontSize: '12px' }}>{record.email}</Text>
            )}
          </Space>
        </Space>
      ),
    },
    {
      title: 'Role',
      key: 'role',
      width: 200,
      render: (_, record: TeamMember) => <RoleBadge role={record.role} />,
    },
    {
      title: 'Environment Access',
      key: 'environmentAccess',
      width: 200,
      render: (_, record: TeamMember) => (
        <Space wrap>
          {record.environmentAccess.map(env => (
            <EnvironmentBadge
              key={env}
              environmentId={env as any}
            />
          ))}
        </Space>
      ),
    },
    {
      title: 'Joined',
      dataIndex: 'createdAt',
      key: 'createdAt',
      width: 150,
      render: (date: string) => (
        <Text style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>{formatDateTime(date)}</Text>
      ),
    },
    {
      title: 'Last Active',
      dataIndex: 'lastLoginAt',
      key: 'lastLoginAt',
      width: 150,
      render: (date?: string) =>
        date ? (
          <Text style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>{formatDateTime(date)}</Text>
        ) : (
          <Text type="secondary">Never</Text>
        ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 120,
      render: (_, record: TeamMember) => {
        if (!isAdmin) return null;

        const isCurrentUser = record.userId === user?.userId;
        const isCurrentUserAdmin = isCurrentUser && record.role === 'admin';

        return (
          <Space size="small">
            <Tooltip title={isCurrentUserAdmin ? "You cannot edit your own admin role" : "Edit member"}>
              <Button
                type="text"
                icon={<EditOutlined />}
                onClick={() => handleEditMember(record)}
                disabled={isCurrentUserAdmin}
                aria-label={`Edit ${record.email}`}
              />
            </Tooltip>
            <Tooltip title={isCurrentUser ? "You cannot remove yourself" : "Remove member"}>
              <Popconfirm
                title="Remove team member?"
                description={`Remove ${record.email} from the team? This action cannot be undone.`}
                onConfirm={() => handleRemoveMember(record.userId, record.email)}
                okText="Remove"
                okType="danger"
                cancelText="Cancel"
                disabled={isCurrentUser}
              >
                <Button
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  loading={deleting === record.userId}
                  disabled={isCurrentUser}
                  aria-label={`Remove ${record.email}`}
                />
              </Popconfirm>
            </Tooltip>
          </Space>
        );
      },
    },
  ];

  if (authLoading || loading) {
    return (
      <div style={{ padding: '48px', textAlign: 'center' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return (
    <>
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <Title level={2} style={{ marginBottom: '8px' }}>
            <UserOutlined style={{ marginRight: 8 }} />
            Team
          </Title>
          <Text type="secondary">
            Manage team members, roles, and environment access
          </Text>
        </div>
          {isAdmin && (
            <Button
              type="primary"
              icon={<PlusOutlined />}
              size="large"
              onClick={() => setIsInviteModalOpen(true)}
              aria-label="Invite team member"
            >
              Invite Member
            </Button>
          )}
        </div>

        {/* Tabs */}
        <Tabs activeKey={activeTab} onChange={setActiveTab}>
          <TabPane
            tab={
              <span>
                <UserOutlined style={{ marginRight: 8 }} />
                Team Members ({members.length})
              </span>
            }
            key="members"
          >
            {members.length === 0 ? (
              <Card>
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={
                    <Space direction="vertical" size="small">
                      <Title level={4} style={{ marginTop: '16px' }}>
                        No team members yet
                      </Title>
                      <Paragraph type="secondary">
                        Invite your first team member to collaborate on projects
                      </Paragraph>
                    </Space>
                  }
                >
                  {isAdmin && (
                    <Button
                      type="primary"
                      icon={<PlusOutlined />}
                      onClick={() => setIsInviteModalOpen(true)}
                    >
                      Invite Member
                    </Button>
                  )}
                </Empty>
              </Card>
            ) : (
              <Card>
                <Table
                  columns={columns}
                  dataSource={members}
                  rowKey="userId"
                  pagination={{
                    defaultPageSize: 10,
                    showSizeChanger: true,
                    pageSizeOptions: ['10', '25', '50', '100'],
                    showTotal: total => `Total ${total} members`,
                  }}
                />
              </Card>
            )}
          </TabPane>

          {isAdmin && (
            <TabPane
              tab={
                <span>
                  <MailOutlined style={{ marginRight: 8 }} />
                  Pending Invitations ({pendingInvitationsCount})
                </span>
              }
              key="invitations"
            >
              <PendingInvitations
                refreshTrigger={invitationTrigger}
                onInvitationChange={fetchMembers}
                onCountChange={setPendingInvitationsCount}
              />
            </TabPane>
          )}
        </Tabs>

        {/* Info Banner */}
        <Card style={{ background: '#f6f8fa' }}>
          <Space direction="vertical" size="small">
            <Text strong>About Team Roles</Text>
            <Paragraph type="secondary" style={{ marginBottom: 0 }}>
              <Space direction="vertical" size={4}>
                <Text>
                  <CrownOutlined style={{ color: '#faad14' }} /> <strong>Admin:</strong> Full access
                  to all environments and team management
                </Text>
                <Text>
                  <CodeOutlined style={{ color: '#1890ff' }} /> <strong>Developer:</strong> Limited
                  to assigned environments
                </Text>
                <Text>
                  <RobotOutlined style={{ color: '#722ed1' }} /> <strong>Coder:</strong> Ask tool
                  access only (for AI coding assistants)
                </Text>
              </Space>
            </Paragraph>
          </Space>
        </Card>
      </Space>

      {/* Invite Member Modal */}
      <InviteMemberModal
        open={isInviteModalOpen}
        onCancel={() => setIsInviteModalOpen(false)}
        onSuccess={handleInvitationSent}
      />

      {/* Edit Member Modal */}
      <Modal
        open={isEditModalOpen}
        title={`Edit ${editingMember?.email}`}
        onCancel={() => setIsEditModalOpen(false)}
        footer={
          <Space>
            <Button onClick={() => setIsEditModalOpen(false)}>Cancel</Button>
            <Button type="primary" loading={updating} onClick={() => editForm.submit()}>
              Save Changes
            </Button>
          </Space>
        }
        width={500}
      >
        <Form form={editForm} layout="vertical" onFinish={handleUpdateMember}>
          <Form.Item
            label="Role"
            name="role"
            rules={[{ required: true, message: 'Please select a role' }]}
            extra={
              editingMember?.userId === user?.userId && editingMember?.role === 'admin'
                ? "You cannot change your own admin role"
                : "Admins have full access to all environments"
            }
          >
            <Select
              disabled={editingMember?.userId === user?.userId && editingMember?.role === 'admin'}
              options={[
                { value: 'admin', label: 'Admin' },
                { value: 'developer', label: 'Developer' },
                { value: 'coder', label: 'Coder' },
              ]}
              onChange={(value) => {
                // When role changes to admin, auto-select all environments
                if (value === 'admin') {
                  editForm.setFieldsValue({
                    environmentAccess: ['staging', 'production'],
                  });
                }
              }}
            />
          </Form.Item>

          <Form.Item
            noStyle
            shouldUpdate={(prevValues, currentValues) => prevValues.role !== currentValues.role}
          >
            {({ getFieldValue }) => {
              const isAdminRole = getFieldValue('role') === 'admin';
              return (
                <Form.Item
                  label="Environment Access"
                  name="environmentAccess"
                  rules={[
                    {
                      required: true,
                      message: 'Please select at least one environment',
                      type: 'array',
                      min: 1,
                    },
                  ]}
                  extra={isAdminRole ? 'Admins automatically have access to all environments' : 'Select which environments this developer can access'}
                >
                  <Select
                    mode="multiple"
                    placeholder="Select environments"
                    disabled={isAdminRole}
                    options={ENVIRONMENT_OPTIONS.map(opt => ({
                      value: opt.value,
                      label: (
                        <Space>
                          {opt.icon}
                          {opt.label}
                        </Space>
                      ),
                    }))}
                  />
                </Form.Item>
              );
            }}
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
