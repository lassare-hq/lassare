/**
 * Policy List Component
 *
 * Displays approval policies for a project with management actions.
 *
 * Features:
 * - List all policies for a project
 * - Show default policy indicator
 * - Display approvers and urgency
 * - Add/Edit/Delete actions (admin only)
 * - Policy validation status
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';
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
  App,
  Badge,
} from 'antd';
import {
  PlusOutlined,
  FileProtectOutlined,
  EditOutlined,
  DeleteOutlined,
  StarFilled,
  ReloadOutlined,
  UserOutlined,
  ApiOutlined,
  ClockCircleOutlined,
  EyeOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';

import { useAuth } from '@/contexts/AuthContext';
import AddPolicyModal from '@/components/policies/AddPolicyModal';
import EditPolicyModal from '@/components/policies/EditPolicyModal';
import api from '@/services/api-client';
import type { Policy, PolicyListResponse, Approver, ApproverListResponse } from '@/types/approver';
import { getUrgencyLabel, getUrgencyColor, isSystemApprover } from '@/types/approver';

const { Text, Paragraph } = Typography;

interface PolicyListProps {
  projectId: string;
  onRefresh?: () => void;
  onAdd?: () => void;
  /** External control for add modal visibility */
  addModalOpen?: boolean;
  /** Callback when add modal should close */
  onAddModalClose?: () => void;
}

export default function PolicyList({ projectId, onRefresh, onAdd, addModalOpen, onAddModalClose }: PolicyListProps): React.JSX.Element {
  const { user, isAuthenticated, isLoading: authLoading } = useAuth();
  const { message, modal } = App.useApp();

  const [policies, setPolicies] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [initialLoadDone, setInitialLoadDone] = useState(false);
  const [internalAddModalOpen, setInternalAddModalOpen] = useState(false);

  // Use external control if provided, otherwise use internal state
  const isAddModalOpen = addModalOpen !== undefined ? addModalOpen : internalAddModalOpen;
  const setIsAddModalOpen = (open: boolean) => {
    if (open) {
      setInternalAddModalOpen(true);
    } else {
      setInternalAddModalOpen(false);
      onAddModalClose?.();
    }
  };
  const [editingPolicy, setEditingPolicy] = useState<Policy | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [isViewMode, setIsViewMode] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [approversMap, setApproversMap] = useState<Map<string, Approver>>(new Map());

  const isAdmin = user?.role === 'admin';

  // Fetch policies and approvers when authenticated
  useEffect(() => {
    if (!authLoading && isAuthenticated && projectId && !initialLoadDone) {
      fetchPolicies();
      fetchApprovers();
      setInitialLoadDone(true);
    }
  }, [authLoading, isAuthenticated, projectId, initialLoadDone]);

  const fetchPolicies = async () => {
    setLoading(true);
    try {
      const response = await api.get<PolicyListResponse>(`/projects/${projectId}/policies`);
      setPolicies(response.data.policies);
    } catch (error: any) {
      message.error(error.message || 'Failed to load policies');
      console.error('Failed to load policies:', error);
    } finally {
      setLoading(false);
    }
  };

  const fetchApprovers = async () => {
    try {
      const response = await api.get<ApproverListResponse>('/approvers');
      const map = new Map<string, Approver>();
      response.data.approvers.forEach(a => map.set(a.approverId, a));
      setApproversMap(map);
    } catch (error: any) {
      console.error('Failed to load approvers:', error);
    }
  };

  const handleView = (policy: Policy) => {
    setEditingPolicy(policy);
    setIsViewMode(true);
    setIsEditModalOpen(true);
  };

  const handleEdit = (policy: Policy) => {
    setEditingPolicy(policy);
    setIsViewMode(false);
    setIsEditModalOpen(true);
  };

  const handleDelete = async (policy: Policy) => {
    modal.confirm({
      title: `Delete Policy "${policy.displayName}"?`,
      content: policy.isDefault
        ? 'This is the default policy. You must set another policy as default first.'
        : 'Are you sure you want to delete this policy? This action cannot be undone.',
      okText: 'Delete',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        setDeleting(policy.policyId);
        try {
          await api.delete(`/projects/${projectId}/policies/${policy.policyId}`);
          message.success('Policy deleted');
          fetchPolicies();
        } catch (error: any) {
          if (error.message?.includes('default')) {
            message.error('Cannot delete the default policy. Set another policy as default first.');
          } else if (error.message?.includes('only policy')) {
            message.error('Cannot delete the only policy. Create another policy first.');
          } else {
            message.error(error.message || 'Failed to delete policy');
          }
          console.error('Failed to delete policy:', error);
        } finally {
          setDeleting(null);
        }
      },
    });
  };

  const getApproverName = (approverId: string): string => {
    const approver = approversMap.get(approverId);
    return approver?.displayName || approverId;
  };

  const getApproverIcon = (approverId: string): React.ReactNode => {
    const approver = approversMap.get(approverId);
    return approver && isSystemApprover(approver) ? <ApiOutlined /> : <UserOutlined />;
  };

  /**
   * Get detailed tooltip content for approver (shows channels/webhook ID)
   */
  const getApproverTooltip = (approverId: string): React.ReactNode => {
    const approver = approversMap.get(approverId);
    if (!approver) return approverId;

    const lines: string[] = [approver.displayName];

    if (isSystemApprover(approver)) {
      // System approver - show webhook ID
      if (approver.webhookId) {
        lines.push(`Webhook: ${approver.webhookId}`);
      }
    } else {
      // Person approver - show channels
      approver.channels?.forEach(ch => {
        if (ch.channelType === 'email') {
          lines.push(`Email: ${ch.channelId}`);
        } else if (ch.channelType === 'slack_user') {
          const display = ch.slackHandle || ch.slackDisplayName || ch.channelId;
          lines.push(`Slack: @${display} (${ch.channelId})`);
        } else if (ch.channelType === 'slack_channel') {
          const display = ch.slackDisplayName || ch.channelId;
          lines.push(`Channel: #${display} (${ch.channelId})`);
        }
      });
    }

    return lines.map((line, i) => <div key={i}>{line}</div>);
  };

  // Table columns
  const columns: ColumnsType<Policy> = [
    {
      title: 'Policy',
      key: 'policy',
      width: 280,
      render: (_, record) => (
        <Space>
          <FileProtectOutlined style={{ fontSize: '16px', color: '#1890ff' }} />
          <Space direction="vertical" size={0}>
            <Space>
              <Text
                strong
                style={{ cursor: 'pointer', color: '#1890ff' }}
                onClick={() => handleView(record)}
              >
                {record.displayName}
              </Text>
              {record.isDefault && (
                <Tag color="gold" icon={<StarFilled />}>
                  Default
                </Tag>
              )}
            </Space>
            {record.description && (
              <Text type="secondary" style={{ fontSize: '12px' }}>
                {record.description}
              </Text>
            )}
            <Text type="secondary" style={{ fontSize: '11px', color: '#bfbfbf' }}>
              ID: {record.policyId}
            </Text>
          </Space>
        </Space>
      ),
    },
    {
      title: 'Approvers',
      key: 'approvers',
      width: 320,
      render: (_, record) => (
        <Space wrap size={[4, 4]}>
          {record.approvers.slice(0, 3).map(approverId => (
            <Tooltip key={approverId} title={getApproverTooltip(approverId)}>
              <Tag icon={getApproverIcon(approverId)}>
                <span style={{ maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block', verticalAlign: 'middle' }}>
                  {getApproverName(approverId)}
                </span>
              </Tag>
            </Tooltip>
          ))}
          {record.approvers.length > 3 && (
            <Tooltip title={record.approvers.slice(3).map(getApproverName).join(', ')}>
              <Tag>+{record.approvers.length - 3} more</Tag>
            </Tooltip>
          )}
        </Space>
      ),
    },
    {
      title: 'Escalation',
      key: 'escalation',
      width: 320,
      render: (_, record) => (
        record.escalation && record.escalation.approvers.length > 0 ? (
          <Space wrap size={[4, 4]}>
            {record.escalation.approvers.slice(0, 3).map(approverId => (
              <Tooltip key={approverId} title={getApproverTooltip(approverId)}>
                <Tag icon={getApproverIcon(approverId)} color="orange">
                  <span style={{ maxWidth: '120px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'inline-block', verticalAlign: 'middle' }}>
                    {getApproverName(approverId)}
                  </span>
                </Tag>
              </Tooltip>
            ))}
            {record.escalation.approvers.length > 3 && (
              <Tooltip title={record.escalation.approvers.slice(3).map(getApproverName).join(', ')}>
                <Tag color="orange">+{record.escalation.approvers.length - 3} more</Tag>
              </Tooltip>
            )}
          </Space>
        ) : (
          <Text type="secondary">—</Text>
        )
      ),
    },
    {
      title: 'Urgency',
      key: 'urgency',
      width: 150,
      render: (_, record) => (
        <Tag color={getUrgencyColor(record.urgency)} icon={<ClockCircleOutlined />}>
          {getUrgencyLabel(record.urgency)}
        </Tag>
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      width: 150,
      render: (_, record) => (
        <Space size="small">
          <Tooltip title="View policy">
            <Button
              type="text"
              icon={<EyeOutlined />}
              onClick={() => handleView(record)}
              aria-label={`View ${record.displayName}`}
            />
          </Tooltip>
          {isAdmin && (
            <Tooltip title="Edit policy">
              <Button
                type="text"
                icon={<EditOutlined />}
                onClick={() => handleEdit(record)}
                aria-label={`Edit ${record.displayName}`}
              />
            </Tooltip>
          )}
          {isAdmin && (
            <Tooltip title={record.isDefault ? 'Cannot delete default policy' : 'Delete policy'}>
              <Button
                type="text"
                danger
                icon={<DeleteOutlined />}
                onClick={() => handleDelete(record)}
                loading={deleting === record.policyId}
                disabled={record.isDefault}
                aria-label={`Delete ${record.displayName}`}
              />
            </Tooltip>
          )}
        </Space>
      ),
    },
  ];

  // Call onRefresh callback if provided
  const handleRefresh = () => {
    fetchPolicies();
    if (onRefresh) onRefresh();
  };

  // Call onAdd callback if provided
  const handleAdd = () => {
    setIsAddModalOpen(true);
    if (onAdd) onAdd();
  };

  return (
    <div>
      {/* Policy Table */}
      <Card>
        {loading ? (
          <div style={{ padding: '48px', textAlign: 'center' }}>
            <Spin />
          </div>
        ) : policies.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <Space direction="vertical" size="small">
                <Text>No policies configured</Text>
                <Paragraph type="secondary">
                  Create your first approval policy to define how requests are handled
                </Paragraph>
              </Space>
            }
          >
            {isAdmin && (
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={handleAdd}
              >
                Create Policy
              </Button>
            )}
          </Empty>
        ) : (
          <Table
            columns={columns}
            dataSource={policies}
            rowKey="policyId"
            pagination={false}
          />
        )}
      </Card>

      {/* Info Note */}
      {policies.length > 0 && (
        <div style={{ marginTop: '16px', padding: '12px', background: '#f6f8fa', borderRadius: '4px' }}>
          <Text type="secondary" style={{ fontSize: '12px' }}>
            <StarFilled style={{ color: '#faad14' }} /> The default policy is used when no specific policy is specified in the approval request.
            Only verified approvers from the Approver Directory can be assigned to policies.
          </Text>
        </div>
      )}

      {/* Add Policy Modal */}
      <AddPolicyModal
        projectId={projectId}
        open={isAddModalOpen}
        onCancel={() => setIsAddModalOpen(false)}
        onSuccess={() => {
          setIsAddModalOpen(false);
          fetchPolicies();
        }}
      />

      {/* Edit Policy Modal */}
      <EditPolicyModal
        policy={editingPolicy}
        projectId={projectId}
        open={isEditModalOpen}
        readOnly={isViewMode}
        onCancel={() => {
          setIsEditModalOpen(false);
          setEditingPolicy(null);
          setIsViewMode(false);
        }}
        onSuccess={() => {
          setIsEditModalOpen(false);
          setEditingPolicy(null);
          setIsViewMode(false);
          fetchPolicies();
        }}
      />
    </div>
  );
}
