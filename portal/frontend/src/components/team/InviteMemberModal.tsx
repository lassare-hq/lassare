/**
 * Invite Member Modal
 *
 * Modal for inviting new team members with role and environment selection.
 *
 * Features:
 * - Email input with validation
 * - Role selection (admin/developer/coder)
 * - Environment access multi-select
 * - Duplicate email validation
 * - Success feedback
 */

'use client';

import React, { useState } from 'react';
import {
  Modal,
  Form,
  Input,
  Select,
  Button,
  App,
  Space,
  Typography,
  Alert,
  Divider,
} from 'antd';
import {
  MailOutlined,
  UserAddOutlined,
  CrownOutlined,
  CodeOutlined,
  RobotOutlined,
  InfoCircleOutlined,
  ExperimentOutlined,
  RocketOutlined,
} from '@ant-design/icons';
import api from '@/services/api-client';

const { Text } = Typography;

interface InviteMemberModalProps {
  open: boolean;
  onCancel: () => void;
  onSuccess: () => void;
}

interface InviteFormData {
  email: string;
  role: 'admin' | 'developer' | 'coder';
  environmentAccess: string[];
}

const ROLE_OPTIONS = [
  {
    value: 'admin',
    label: 'Admin',
    description: 'Full access to all environments and team management',
    icon: <CrownOutlined style={{ color: '#faad14' }} />,
  },
  {
    value: 'developer',
    label: 'Developer',
    description: 'Project configuration and API access, no team management',
    icon: <CodeOutlined style={{ color: '#1890ff' }} />,
  },
  {
    value: 'coder',
    label: 'Coder',
    description: 'Ask tool access only - for AI coding assistants (vibe coding)',
    icon: <RobotOutlined style={{ color: '#722ed1' }} />,
  },
];

const ENVIRONMENT_OPTIONS = [
  { value: 'staging', label: 'Staging', icon: <ExperimentOutlined style={{ color: '#1890ff' }} /> },
  { value: 'production', label: 'Production', icon: <RocketOutlined style={{ color: '#ff4d4f' }} /> },
];

export default function InviteMemberModal({
  open,
  onCancel,
  onSuccess,
}: InviteMemberModalProps): React.JSX.Element {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [selectedRole, setSelectedRole] = useState<string>('developer');

  const handleSubmit = async (values: InviteFormData) => {
    setLoading(true);
    try {
      await api.post('/team/invitations', {
        email: values.email,
        role: values.role,
        environmentAccess: values.environmentAccess,
      });

      message.success('Invitation sent successfully!');
      form.resetFields();
      onSuccess();
    } catch (error: any) {
      if (error.error === 'user_exists') {
        message.error('This email is already a team member');
      } else if (error.error === 'invitation_pending') {
        message.error('Invitation already pending for this email');
      } else {
        message.error(error.message || 'Failed to send invitation');
      }
      console.error('Failed to send invitation:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    onCancel();
  };

  return (
    <Modal
      open={open}
      title={
        <Space>
          <UserAddOutlined />
          Invite Team Member
        </Space>
      }
      onCancel={handleCancel}
      footer={
        <Space>
          <Button onClick={handleCancel}>Cancel</Button>
          <Button type="primary" loading={loading} onClick={() => form.submit()}>
            Send Invitation
          </Button>
        </Space>
      }
      width={600}
    >
      <Alert
        message="Team Invitation"
        description="The invitee will receive an email with a secure link to join your team. The invitation expires after 7 days."
        type="info"
        showIcon
        icon={<InfoCircleOutlined />}
        style={{ marginBottom: '24px' }}
      />

      <Form
        form={form}
        layout="vertical"
        onFinish={handleSubmit}
        initialValues={{
          role: 'developer',
          environmentAccess: ['staging'],
        }}
      >
        <Form.Item
          label="Email Address"
          name="email"
          rules={[
            { required: true, message: 'Please enter email address' },
            { type: 'email', message: 'Please enter a valid email' },
          ]}
          extra="We'll send an invitation to this email address"
        >
          <Input
            prefix={<MailOutlined />}
            placeholder="developer@example.com"
            size="large"
            autoFocus
          />
        </Form.Item>

        <Form.Item
          label="Role"
          name="role"
          rules={[{ required: true, message: 'Please select a role' }]}
          extra="Determines what this user can access and manage"
        >
          <Select
            size="large"
            onChange={value => {
              setSelectedRole(value);
              // When role changes to admin, auto-select all environments
              // When role changes to coder, clear environments (they don't need any)
              if (value === 'admin') {
                form.setFieldsValue({
                  environmentAccess: ['staging', 'production'],
                });
              } else if (value === 'coder') {
                form.setFieldsValue({
                  environmentAccess: [],
                });
              }
            }}
            optionLabelProp="label"
            options={ROLE_OPTIONS.map(option => ({
              value: option.value,
              label: option.label,
            }))}
            optionRender={option => {
              const roleOption = ROLE_OPTIONS.find(r => r.value === option.value);
              return roleOption ? (
                <Space direction="vertical" size={0}>
                  <Space>
                    {roleOption.icon}
                    <Text strong>{roleOption.label}</Text>
                  </Space>
                  <Text type="secondary" style={{ fontSize: '12px' }}>
                    {roleOption.description}
                  </Text>
                </Space>
              ) : null;
            }}
          />
        </Form.Item>

        <Form.Item
          label="Environment Access"
          name="environmentAccess"
          rules={[
            {
              required: selectedRole === 'developer',
              message: 'Please select at least one environment',
              type: 'array',
              min: selectedRole === 'developer' ? 1 : 0,
            },
          ]}
          extra={
            selectedRole === 'admin'
              ? 'Admins have full access to all environments by default'
              : selectedRole === 'coder'
              ? 'Coders only access Agent Setup - no environment access needed'
              : 'Select which environments this developer can access'
          }
        >
          <Select
            mode="multiple"
            size="large"
            placeholder="Select environments"
            disabled={selectedRole === 'admin' || selectedRole === 'coder'}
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
      </Form>

      <Divider />

      <Space direction="vertical" size="small" style={{ width: '100%' }}>
        <Text strong>What happens next?</Text>
        <ol style={{ paddingLeft: '20px', marginBottom: 0 }}>
          <li>
            <Text type="secondary">Invitation email is sent with a secure 7-day link</Text>
          </li>
          <li>
            <Text type="secondary">Invitee clicks the link and creates their account</Text>
          </li>
          <li>
            <Text type="secondary">They gain access to your team with the assigned role</Text>
          </li>
        </ol>
      </Space>
    </Modal>
  );
}
