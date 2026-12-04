/**
 * Approver Detail Drawer
 *
 * Side drawer showing approver details with actions.
 *
 * Features:
 * - Approver information display
 * - Channel status with verification actions
 * - System approver support with webhook info
 * - Channel type icons including Teams (TeamsIcon)
 * - Teams channel display with teamsDisplayName
 * - Edit approver details
 * - Remove approver (with warnings)
 * - Activity timeline
 */

'use client';

import React, { useState } from 'react';
import {
  Drawer,
  Descriptions,
  Tag,
  Button,
  Space,
  Typography,
  Divider,
  Timeline,
  Popconfirm,
  App,
  Form,
  Input,
  Alert,
  Tooltip,
} from 'antd';
import {
  MailOutlined,
  SlackOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ExclamationCircleOutlined,
  CloseCircleOutlined,
  SendOutlined,
  EditOutlined,
  DeleteOutlined,
  UserOutlined,
  StarFilled,
  StopOutlined,
  ApiOutlined,
  LinkOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import TeamsIcon from '@/components/icons/TeamsIcon';  // Microsoft Teams icon
import api from '@/services/api-client';
import { useTimezone } from '@/hooks/useTimezone';
import type {
  Approver,
  ApproverChannel,
} from '@/types/approver';
import {
  getApproverStatusColor,
  getApproverStatusLabel,
  getChannelTypeLabel,
  getChannelStatusColor,
  getApproverTypeLabel,
  getApproverTypeColor,
  isSystemApprover,
} from '@/types/approver';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text, Title, Paragraph } = Typography;
const { TextArea } = Input;

interface ApproverDetailDrawerProps {
  approver: Approver | null;
  open: boolean;
  onClose: () => void;
  onUpdate: () => void;
}

export default function ApproverDetailDrawer({
  approver,
  open,
  onClose,
  onUpdate,
}: ApproverDetailDrawerProps): React.JSX.Element {
  const { message, modal } = App.useApp();
  const { formatDateTime } = useTimezone();
  const [editForm] = Form.useForm();
  const [isEditing, setIsEditing] = useState(false);
  const [loading, setLoading] = useState(false);
  const [sendingVerification, setSendingVerification] = useState<number | null>(null);
  const [revokingVerification, setRevokingVerification] = useState(false);
  const [testingWebhook, setTestingWebhook] = useState(false);

  if (!approver) {
    return <></>;
  }

  const handleEdit = () => {
    editForm.setFieldsValue({
      displayName: approver.displayName,
      notes: approver.notes || '',
    });
    setIsEditing(true);
  };

  const handleSaveEdit = async (values: { displayName: string; notes?: string }) => {
    setLoading(true);
    try {
      await api.put(`/approvers/${approver.approverId}`, {
        displayName: values.displayName,
        notes: values.notes,
      });
      message.success('Approver updated successfully');
      setIsEditing(false);
      onUpdate();
    } catch (error: any) {
      message.error(error.message || 'Failed to update approver');
      console.error('Failed to update approver:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleSendVerification = async (channelIndex: number) => {
    setSendingVerification(channelIndex);
    try {
      await api.post(`/approvers/${approver.approverId}/verify`, {
        channelIndex,
      });
      message.success('Verification sent successfully');
      onUpdate();
    } catch (error: any) {
      message.error(error.message || 'Failed to send verification');
      console.error('Failed to send verification:', error);
    } finally {
      setSendingVerification(null);
    }
  };

  const handleRemove = () => {
    // Check if approver is used in policies
    const warningMessage = approver.status === 'verified'
      ? 'This approver is verified and may be assigned to policies. Removing them will affect those policies.'
      : 'Are you sure you want to remove this approver?';

    modal.confirm({
      title: 'Remove Approver?',
      icon: <ExclamationCircleOutlined />,
      content: warningMessage,
      okText: 'Remove',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        try {
          await api.delete(`/approvers/${approver.approverId}`);
          message.success('Approver removed');
          onClose();
          onUpdate();
        } catch (error: any) {
          message.error(error.message || 'Failed to remove approver');
          console.error('Failed to remove approver:', error);
        }
      },
    });
  };

  const handleRevokeVerification = () => {
    modal.confirm({
      title: 'Revoke Verification?',
      icon: <StopOutlined />,
      content: 'This will cancel the pending verification and reset the approver to draft status. The verification link will no longer work.',
      okText: 'Revoke',
      okType: 'danger',
      cancelText: 'Cancel',
      onOk: async () => {
        setRevokingVerification(true);
        try {
          await api.post(`/approvers/${approver.approverId}/revoke-verification`);
          message.success('Verification revoked');
          onUpdate();
        } catch (error: any) {
          message.error(error.message || 'Failed to revoke verification');
          console.error('Failed to revoke verification:', error);
        } finally {
          setRevokingVerification(false);
        }
      },
    });
  };

  // Test webhook for system approvers
  const handleTestWebhook = async () => {
    if (!approver.webhookId) return;

    setTestingWebhook(true);
    try {
      // Test the webhook and verify the system approver
      const response = await api.post(`/webhooks/${approver.webhookId}/test`);
      const testResult = response.data as { success?: boolean; statusCode?: number; error?: string };

      if (testResult.success || (testResult.statusCode && testResult.statusCode >= 200 && testResult.statusCode < 300)) {
        // Verify the system approver
        await api.post(`/approvers/${approver.approverId}/verify-webhook`, {
          success: true,
          responseCode: testResult.statusCode,
        });
        message.success('Webhook test successful! Approver is now verified.');
        onUpdate();
      } else {
        message.error(`Webhook test failed: ${testResult.error || 'Unknown error'}`);
      }
    } catch (error: any) {
      message.error(error.message || 'Failed to test webhook');
      console.error('Failed to test webhook:', error);
    } finally {
      setTestingWebhook(false);
    }
  };

  const getChannelIcon = (channel: ApproverChannel) => {
    switch (channel.channelType) {
      case 'email':
        return <MailOutlined />;
      case 'slack_user':
      case 'slack_channel':
        return <SlackOutlined />;
      // Microsoft Teams channels
      case 'teams_user':
      case 'teams_channel':
        return <TeamsIcon />;
      default:
        return <MailOutlined />;
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'verified':
        return <CheckCircleOutlined style={{ color: '#52c41a' }} />;
      case 'verification_sent':
      case 'pending':
        return <ClockCircleOutlined style={{ color: '#1890ff' }} />;
      case 'expired':
        return <ExclamationCircleOutlined style={{ color: '#faad14' }} />;
      case 'failed':
      case 'declined':
        return <CloseCircleOutlined style={{ color: '#ff4d4f' }} />;
      default:
        return <ClockCircleOutlined />;
    }
  };

  const canSendVerification = (channel: ApproverChannel) => {
    return ['pending', 'expired', 'failed'].includes(channel.status);
  };

  const canResendVerification = (channel: ApproverChannel) => {
    return channel.status === 'verification_sent';
  };

  return (
    <Drawer
      title={
        <Space>
          {isSystemApprover(approver) ? (
            <ApiOutlined style={{ color: '#722ed1' }} />
          ) : (
            <UserOutlined style={{ color: '#1890ff' }} />
          )}
          Approver Details
        </Space>
      }
      placement="right"
      open={open}
      onClose={onClose}
      width={500}
      extra={
        <Space>
          {!isEditing && (
            <>
              <Button icon={<EditOutlined />} onClick={handleEdit}>
                Edit
              </Button>
              {approver.status === 'pending_verify' ? (
                <Tooltip title="Cancel pending verification and reset to draft">
                  <Button
                    danger
                    icon={<StopOutlined />}
                    onClick={handleRevokeVerification}
                    loading={revokingVerification}
                  >
                    Revoke
                  </Button>
                </Tooltip>
              ) : (
                <Button danger icon={<DeleteOutlined />} onClick={handleRemove}>
                  Remove
                </Button>
              )}
            </>
          )}
        </Space>
      }
    >
      {isEditing ? (
        <Form
          form={editForm}
          layout="vertical"
          onFinish={handleSaveEdit}
        >
          <Form.Item
            label="Display Name"
            name="displayName"
            rules={[
              { required: true, message: 'Please enter a display name' },
              { max: 100, message: 'Maximum 100 characters' },
            ]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            label="Notes"
            name="notes"
            rules={[{ max: 500, message: 'Maximum 500 characters' }]}
          >
            <TextArea rows={3} showCount maxLength={500} />
          </Form.Item>
          <Space>
            <Button onClick={() => setIsEditing(false)}>Cancel</Button>
            <Button type="primary" htmlType="submit" loading={loading}>
              Save Changes
            </Button>
          </Space>
        </Form>
      ) : (
        <>
          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="Approver ID">
              <Text code>{approver.approverId}</Text>
            </Descriptions.Item>
            <Descriptions.Item label="Display Name">
              {approver.displayName}
            </Descriptions.Item>
            {/* Show approver type */}
            <Descriptions.Item label="Type">
              <Tag
                color={getApproverTypeColor(approver.approverType || 'person')}
                icon={isSystemApprover(approver) ? <ApiOutlined /> : <UserOutlined />}
              >
                {getApproverTypeLabel(approver.approverType || 'person')}
              </Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Environment">
              <EnvironmentBadge environmentId={approver.environmentId} />
            </Descriptions.Item>
            <Descriptions.Item label="Status">
              <Tag color={getApproverStatusColor(approver.status)}>
                {getApproverStatusLabel(approver.status)}
              </Tag>
            </Descriptions.Item>
            <Descriptions.Item label="Created">
              {formatDateTime(approver.createdAt)}
            </Descriptions.Item>
            <Descriptions.Item label="Created By">
              {approver.createdBy}
            </Descriptions.Item>
            {approver.verifiedAt && (
              <Descriptions.Item label="Verified">
                {formatDateTime(approver.verifiedAt)}
              </Descriptions.Item>
            )}
            {approver.notes && (
              <Descriptions.Item label="Notes">
                {approver.notes}
              </Descriptions.Item>
            )}
          </Descriptions>

          {/* Show webhook config for system approvers, channels for person approvers */}
          {isSystemApprover(approver) ? (
            <>
              <Divider orientation="left">Webhook Configuration</Divider>

              {approver.webhookId ? (
                <div
                  style={{
                    padding: '16px',
                    border: '1px solid #f0f0f0',
                    borderRadius: '8px',
                    background: '#fafafa',
                  }}
                >
                  <Space direction="vertical" style={{ width: '100%' }} size="middle">
                    <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                      <Space>
                        <ApiOutlined style={{ fontSize: '20px', color: '#722ed1' }} />
                        <div>
                          <Text strong>Webhook</Text>
                          <br />
                          <Text style={{ fontSize: '13px' }}>{approver.webhookName || approver.webhookId}</Text>
                          {approver.webhookName && approver.webhookId && (
                            <>
                              <br />
                              <Text code type="secondary" style={{ fontSize: '11px' }}>{approver.webhookId}</Text>
                            </>
                          )}
                        </div>
                      </Space>
                      <Tooltip title="Test webhook and verify approver">
                        <Button
                          type="primary"
                          icon={<ThunderboltOutlined />}
                          loading={testingWebhook}
                          onClick={handleTestWebhook}
                          disabled={approver.status === 'verified'}
                        >
                          {approver.status === 'verified' ? 'Verified' : 'Test Webhook'}
                        </Button>
                      </Tooltip>
                    </Space>

                    {approver.status === 'draft' && (
                      <Alert
                        message="Verification Required"
                        description="Click 'Test Webhook' to verify this system approver. The webhook must respond with a 2xx status code."
                        type="info"
                        showIcon
                      />
                    )}

                    {approver.status === 'verified' && (
                      <Alert
                        message="Webhook Verified"
                        description="This system approver is verified and can be assigned to policies."
                        type="success"
                        showIcon
                      />
                    )}

                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      <LinkOutlined /> When assigned to a policy, approval requests will be sent to this webhook via HTTP POST with HMAC signature.
                    </Text>
                  </Space>
                </div>
              ) : (
                <Alert
                  message="No webhook configured"
                  description="This system approver needs a webhook to receive notifications."
                  type="warning"
                  showIcon
                />
              )}
            </>
          ) : (
            <>
          <Divider orientation="left">Notification Channels</Divider>

          {approver.channels.length === 0 ? (
            <Alert
              message="No channels configured"
              description="Add at least one notification channel for this approver."
              type="warning"
              showIcon
            />
          ) : (
            <Space direction="vertical" style={{ width: '100%' }} size="middle">
              {approver.channels.map((channel, index) => (
                <div
                  key={index}
                  style={{
                    padding: '12px 16px',
                    border: '1px solid #f0f0f0',
                    borderRadius: '8px',
                    background: '#fafafa',
                  }}
                >
                  <Space
                    style={{
                      width: '100%',
                      justifyContent: 'space-between',
                    }}
                  >
                    <Space>
                      {getChannelIcon(channel)}
                      <div>
                        <Space size={4}>
                          <Text strong>{getChannelTypeLabel(channel.channelType)}</Text>
                          {/* Show primary channel indicator */}
                          {channel.isPrimary && (
                            <Tooltip title="Primary channel (notified first)">
                              <StarFilled style={{ color: '#faad14', fontSize: 12 }} />
                            </Tooltip>
                          )}
                        </Space>
                        <br />
                        {/* Show Slack handle/name instead of raw ID for Slack channels */}
                        {(channel.channelType === 'slack_user' || channel.channelType === 'slack_channel') && channel.slackDisplayName ? (
                          <>
                            <Text style={{ fontSize: '13px' }}>
                              {channel.slackDisplayName}
                            </Text>
                            <br />
                            <Text type="secondary" style={{ fontSize: '11px' }}>
                              {/* slackHandle already includes @ or # prefix from Gateway */}
                              {channel.slackHandle || channel.channelId}
                            </Text>
                          </>
                        ) : /* Phase 47: Show Teams display name if available */
                        (channel.channelType === 'teams_user' || channel.channelType === 'teams_channel') && channel.teamsDisplayName ? (
                          <>
                            <Text style={{ fontSize: '13px' }}>
                              {channel.teamsDisplayName}
                            </Text>
                            <br />
                            <Text type="secondary" style={{ fontSize: '11px' }}>
                              {channel.channelId}
                            </Text>
                          </>
                        ) : (
                          <Text type="secondary" style={{ fontSize: '12px' }}>
                            {channel.channelId}
                          </Text>
                        )}
                      </div>
                    </Space>
                    <Space>
                      <Tag color={getChannelStatusColor(channel.status)}>
                        {getStatusIcon(channel.status)} {channel.status.replace('_', ' ')}
                      </Tag>
                      {(canSendVerification(channel) || canResendVerification(channel)) && (
                        <Button
                          size="small"
                          icon={<SendOutlined />}
                          loading={sendingVerification === index}
                          onClick={() => handleSendVerification(index)}
                        >
                          {canResendVerification(channel) ? 'Resend' : 'Verify'}
                        </Button>
                      )}
                    </Space>
                  </Space>
                  {channel.verifiedAt && (
                    <Text
                      type="secondary"
                      style={{ fontSize: '11px', display: 'block', marginTop: '4px' }}
                    >
                      Verified: {formatDateTime(channel.verifiedAt)}
                    </Text>
                  )}
                  {channel.verificationSentAt && channel.status === 'verification_sent' && (
                    <Text
                      type="secondary"
                      style={{ fontSize: '11px', display: 'block', marginTop: '4px' }}
                    >
                      Sent: {formatDateTime(channel.verificationSentAt)}
                    </Text>
                  )}
                  {channel.errorMessage && (
                    <Text
                      type="danger"
                      style={{ fontSize: '11px', display: 'block', marginTop: '4px' }}
                    >
                      Error: {channel.errorMessage}
                    </Text>
                  )}
                </div>
              ))}
            </Space>
          )}
            </>
          )}

          <Divider orientation="left">Activity</Divider>

          <Timeline
            items={[
              {
                color: 'green',
                children: (
                  <>
                    <Text>Created by {approver.createdBy}</Text>
                    <br />
                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      {formatDateTime(approver.createdAt)}
                    </Text>
                  </>
                ),
              },
              ...(approver.verifiedAt
                ? [
                    {
                      color: 'green',
                      children: (
                        <>
                          <Text>Verified</Text>
                          <br />
                          <Text type="secondary" style={{ fontSize: '12px' }}>
                            {formatDateTime(approver.verifiedAt)}
                          </Text>
                        </>
                      ),
                    },
                  ]
                : []),
              ...(approver.updatedAt
                ? [
                    {
                      color: 'blue',
                      children: (
                        <>
                          <Text>Last updated</Text>
                          <br />
                          <Text type="secondary" style={{ fontSize: '12px' }}>
                            {formatDateTime(approver.updatedAt)}
                          </Text>
                        </>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </>
      )}
    </Drawer>
  );
}
