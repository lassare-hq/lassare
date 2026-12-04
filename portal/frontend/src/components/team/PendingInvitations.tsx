/**
 * Pending Invitations Component
 *
 * Displays pending team invitations with resend and cancel actions.
 *
 * Features:
 * - List pending invitations with expiration dates
 * - Resend invitation email
 * - Cancel invitation
 * - Expired status indication
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Card,
  Table,
  Typography,
  Space,
  Tag,
  Button,
  message,
  Empty,
  Spin,
  Tooltip,
  Popconfirm,
} from 'antd';
import { MailOutlined, DeleteOutlined, SendOutlined, WarningOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import RoleBadge from './RoleBadge';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';

const { Text } = Typography;

interface Invitation {
  invitationId: string;
  email: string;
  role: 'admin' | 'developer' | 'coder';
  environmentAccess: string[];
  invitedBy: string;
  inviterEmail?: string;
  invitedAt: string;
  expiresAt: string;
  status: 'pending' | 'expired' | 'accepted';
}

interface PendingInvitationsProps {
  onInvitationChange?: () => void;
  onCountChange?: (count: number) => void;
  refreshTrigger?: number;  // Increment to trigger refresh
}

export default function PendingInvitations({
  onInvitationChange,
  onCountChange,
  refreshTrigger,
}: PendingInvitationsProps): React.JSX.Element {
  const { formatDateTime } = useTimezone();
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [resending, setResending] = useState<string | null>(null);
  const [canceling, setCanceling] = useState<string | null>(null);

  useEffect(() => {
    fetchInvitations();
  }, [refreshTrigger]);

  const fetchInvitations = async () => {
    setLoading(true);
    try {
      // Fetch both pending and expired invitations
      const [pendingResponse, expiredResponse] = await Promise.all([
        api.get<{ invitations: Invitation[]; total: number }>('/team/invitations', {
          params: { status: 'pending' },
        }),
        api.get<{ invitations: Invitation[]; total: number }>('/team/invitations', {
          params: { status: 'expired' },
        }),
      ]);

      // Combine and sort: expired first (need attention), then pending
      const allInvitations = [
        ...expiredResponse.data.invitations,
        ...pendingResponse.data.invitations,
      ];

      setInvitations(allInvitations);
      // Only report pending count for tab badge (expired shown in list but not counted)
      onCountChange?.(pendingResponse.data.invitations.length);
    } catch (error: any) {
      message.error(error.message || 'Failed to load invitations');
      console.error('Failed to load invitations:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleResendInvitation = async (invitationId: string, email: string) => {
    setResending(invitationId);
    try {
      await api.post(`/team/invitations/${invitationId}/resend`);
      message.success(`Invitation resent to ${email}`);
      fetchInvitations();
      onInvitationChange?.();
    } catch (error: any) {
      message.error(error.message || 'Failed to resend invitation');
      console.error('Failed to resend invitation:', error);
    } finally {
      setResending(null);
    }
  };

  const handleCancelInvitation = async (invitationId: string, email: string) => {
    setCanceling(invitationId);
    try {
      await api.delete(`/team/invitations/${invitationId}`);
      message.success(`Canceled invitation for ${email}`);
      fetchInvitations();
      onInvitationChange?.();
    } catch (error: any) {
      message.error(error.message || 'Failed to cancel invitation');
      console.error('Failed to cancel invitation:', error);
    } finally {
      setCanceling(null);
    }
  };

  const isExpired = (expiresAt: string): boolean => {
    return new Date(expiresAt) < new Date();
  };

  const getExpirationStatus = (invitation: Invitation) => {
    if (invitation.status === 'expired' || isExpired(invitation.expiresAt)) {
      return {
        tag: (
          <Tag icon={<WarningOutlined />} color="error">
            Expired
          </Tag>
        ),
        expired: true,
      };
    }

    const expiresDate = new Date(invitation.expiresAt);
    const now = new Date();
    const daysLeft = Math.ceil((expiresDate.getTime() - now.getTime()) / (1000 * 60 * 60 * 24));

    if (daysLeft <= 1) {
      return {
        tag: (
          <Tag color="warning">
            Expires in {daysLeft} day{daysLeft > 1 ? 's' : ''}
          </Tag>
        ),
        expired: false,
      };
    }

    return {
      tag: <Tag color="blue">Expires in {daysLeft} days</Tag>,
      expired: false,
    };
  };

  // Table columns
  const columns: ColumnsType<Invitation> = [
    {
      title: 'Email',
      key: 'email',
      render: (_, record: Invitation) => (
        <Space>
          <MailOutlined style={{ color: record.status === 'expired' ? '#bfbfbf' : '#1890ff' }} />
          <Text strong={record.status !== 'expired'}>{record.email}</Text>
        </Space>
      ),
    },
    {
      title: 'Role',
      key: 'role',
      width: 150,
      render: (_, record: Invitation) => <RoleBadge role={record.role} />,
    },
    {
      title: 'Environment Access',
      key: 'environmentAccess',
      width: 200,
      render: (_, record: Invitation) => (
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
      title: 'Status',
      key: 'status',
      width: 150,
      render: (_, record: Invitation) => {
        const { tag } = getExpirationStatus(record);
        return tag;
      },
    },
    {
      title: 'Invited',
      key: 'invitedAt',
      width: 180,
      render: (_, record: Invitation) => (
        <Space direction="vertical" size={0}>
          <Text style={{ fontSize: '12px' }}>
            {formatDateTime(record.invitedAt)}
          </Text>
          <Text type="secondary" style={{ fontSize: '11px' }}>
            by {record.inviterEmail || record.invitedBy}
          </Text>
        </Space>
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 150,
      render: (_, record: Invitation) => {
        const { expired } = getExpirationStatus(record);

        return (
          <Space size="small">
            <Tooltip
              title={expired ? 'Resend with new expiration date' : 'Resend invitation email'}
            >
              <Button
                type="text"
                icon={<SendOutlined />}
                loading={resending === record.invitationId}
                onClick={() => handleResendInvitation(record.invitationId, record.email)}
              />
            </Tooltip>
            <Popconfirm
              title="Cancel invitation?"
              description={`Cancel invitation for ${record.email}?`}
              onConfirm={() => handleCancelInvitation(record.invitationId, record.email)}
              okText="Cancel Invitation"
              okType="danger"
              cancelText="Keep"
            >
              <Tooltip title="Cancel invitation">
                <Button
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  loading={canceling === record.invitationId}
                />
              </Tooltip>
            </Popconfirm>
          </Space>
        );
      },
    },
  ];

  if (loading) {
    return (
      <Card>
        <div style={{ textAlign: 'center', padding: '48px' }}>
          <Spin size="large" />
        </div>
      </Card>
    );
  }

  if (invitations.length === 0) {
    return (
      <Card>
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No pending or expired invitations" />
      </Card>
    );
  }

  return (
    <Card>
      <Table
        columns={columns}
        dataSource={invitations}
        rowKey="invitationId"
        pagination={{
          pageSize: 10,
          showSizeChanger: true,
          showTotal: total => `Total ${total} invitations`,
        }}
      />
    </Card>
  );
}
