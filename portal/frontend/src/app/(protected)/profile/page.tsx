'use client';

/**
 * User Profile Page
 *
 * Displays and allows editing of:
 * - Personal information (name, avatar)
 * - Password change
 * - Links to other settings
 */

import React, { useState, useEffect } from 'react';
import {
  Typography,
  Card,
  Space,
  Avatar,
  Button,
  Descriptions,
  Modal,
  Form,
  Input,
  message,
  Spin,
  Divider,
  Tag,
  Alert,
  Result,
  Select,
} from 'antd';
import {
  UserOutlined,
  EditOutlined,
  LockOutlined,
  GlobalOutlined,
} from '@ant-design/icons';
import type { Rule } from 'antd/es/form';
import { useAuth } from '@/contexts/AuthContext';
import { useRouter } from 'next/navigation';
import api from '@/services/api-client';
import RoleBadge from '@/components/team/RoleBadge';
import EnvironmentBadge from '@/components/EnvironmentBadge';
import { useTimezone } from '@/hooks/useTimezone';
import { getTimezoneOptions } from '@/utils/timezone';

const { Title, Text } = Typography;

// Environment color mapping (consistent with other pages)
const getEnvironmentColor = (env: string): string => {
  switch (env.toLowerCase()) {
    case 'production':
      return 'green';
    case 'staging':
      return 'blue';
    default:
      return 'default';
  }
};

interface UserProfile {
  userId: string;
  cognitoUserId: string;
  companyId: string;
  email: string;
  fullName: string | null;
  avatarUrl: string | null;
  role: string;
  environmentAccess: string[];
  active: boolean;
  mfaEnabled: boolean;
  createdAt: string;
  lastLoginAt: string | null;
}

export default function ProfilePage(): React.JSX.Element {
  const { user, refreshUser } = useAuth();
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [editModalVisible, setEditModalVisible] = useState(false);
  const [passwordModalVisible, setPasswordModalVisible] = useState(false);
  const [saving, setSaving] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState(false);
  const [editForm] = Form.useForm();
  const [passwordForm] = Form.useForm();

  // Timezone settings
  const { context, setUserTimezone, isInherited, displayName, isLoading: timezoneLoading } = useTimezone();
  const [savingTimezone, setSavingTimezone] = useState(false);

  // Password complexity validation (AWS Cognito policy) - matches signup requirements
  const validatePassword = (_rule: Rule, value: string): Promise<void> => {
    if (!value) {
      return Promise.reject('Password is required');
    }

    if (value.length < 8) {
      return Promise.reject('Password must be at least 8 characters');
    }

    // Password complexity requirements (must have ALL)
    const hasUpperCase = /[A-Z]/.test(value);
    const hasLowerCase = /[a-z]/.test(value);
    const hasNumber = /[0-9]/.test(value);
    const hasSpecialChar = /[^A-Za-z0-9]/.test(value);

    if (!hasUpperCase) {
      return Promise.reject('Password must contain at least one uppercase letter');
    }
    if (!hasLowerCase) {
      return Promise.reject('Password must contain at least one lowercase letter');
    }
    if (!hasNumber) {
      return Promise.reject('Password must contain at least one number');
    }
    if (!hasSpecialChar) {
      return Promise.reject('Password must contain at least one special character');
    }

    return Promise.resolve();
  };

  useEffect(() => {
    fetchProfile();
  }, []);

  const fetchProfile = async () => {
    setLoading(true);
    try {
      const response = await api.get<UserProfile>('/users/me');
      let profileData = response.data;

      // Fetch actual MFA status from Cognito (requires cognitoAccessToken)
      try {
        const cognitoToken = localStorage.getItem('cognitoAccessToken');
        if (cognitoToken) {
          const mfaResponse = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/status`, {
            headers: { Authorization: `Bearer ${cognitoToken}` },
          });
          if (mfaResponse.ok) {
            const mfaData = await mfaResponse.json();
            profileData = { ...profileData, mfaEnabled: mfaData.mfaEnabled };
          }
        }
      } catch (mfaError) {
        console.log('Could not fetch MFA status:', mfaError);
      }

      setProfile(profileData);
    } catch (error) {
      console.error('Failed to fetch profile:', error);
      // Fall back to auth context user data
      if (user) {
        setProfile({
          userId: user.userId,
          cognitoUserId: user.cognitoUserId || '',
          companyId: user.companyId,
          email: user.email,
          fullName: user.fullName || null,
          avatarUrl: user.avatarUrl || null,
          role: user.role,
          environmentAccess: user.environmentAccess || [],
          active: user.active,
          mfaEnabled: user.mfaEnabled || false,
          createdAt: '',
          lastLoginAt: null,
        });
      }
    } finally {
      setLoading(false);
    }
  };

  const handleEditProfile = () => {
    editForm.setFieldsValue({
      fullName: profile?.fullName || '',
      avatarUrl: profile?.avatarUrl || '',
    });
    setEditModalVisible(true);
  };

  const handleSaveProfile = async (values: { fullName: string; avatarUrl: string }) => {
    setSaving(true);
    try {
      await api.patch('/users/me', {
        fullName: values.fullName || null,
        avatarUrl: values.avatarUrl || null,
      });
      message.success('Profile updated successfully');
      setEditModalVisible(false);
      await fetchProfile();
      // Refresh auth context to update header/navbar
      if (refreshUser) {
        await refreshUser();
      }
    } catch (error: any) {
      console.error('Failed to update profile:', error);
      message.error(error.response?.data?.message || 'Failed to update profile');
    } finally {
      setSaving(false);
    }
  };

  const handleChangePassword = async (values: { currentPassword: string; newPassword: string; confirmPassword: string }) => {
    // Clear previous state
    setPasswordError(null);
    setPasswordSuccess(false);

    if (values.newPassword !== values.confirmPassword) {
      setPasswordError('New passwords do not match');
      return;
    }

    setSaving(true);
    try {
      await api.post('/auth/change-password', {
        currentPassword: values.currentPassword,
        newPassword: values.newPassword,
      });
      passwordForm.resetFields();
      setPasswordSuccess(true);
    } catch (error: any) {
      console.error('Failed to change password:', error);
      // Extract error message from various response formats:
      // - Normalized: {message: "..."} from api-client interceptor
      // - FastAPI detail string: {detail: "..."}
      // - FastAPI detail object: {detail: {message: "..."}}
      // - Response data: {response: {data: {message: "..."}}}
      const errorMessage =
        error?.message ||
        error?.detail ||
        error?.response?.data?.detail ||
        error?.response?.data?.message ||
        'Failed to change password';
      setPasswordError(errorMessage);
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '60px' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (!profile && !user) {
    return <div>Loading...</div>;
  }

  const displayProfile = profile || {
    userId: user?.userId || '',
    email: user?.email || '',
    fullName: user?.fullName || null,
    avatarUrl: user?.avatarUrl || null,
    role: user?.role || 'developer',
    companyId: user?.companyId || '',
    environmentAccess: user?.environmentAccess || [],
    mfaEnabled: user?.mfaEnabled || false,
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <div>
        <Title level={2}>Profile</Title>
        <Text type="secondary">Manage your personal information and preferences</Text>
      </div>

      {/* User Info Card */}
      <Card>
        <Space direction="vertical" size="large" style={{ width: '100%' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
            <Avatar
              size={80}
              icon={<UserOutlined />}
              src={displayProfile.avatarUrl}
              style={{ backgroundColor: '#1890ff' }}
            />
            <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
              <Title level={4} style={{ margin: 0, lineHeight: '28px' }}>
                {displayProfile.fullName || displayProfile.email}
              </Title>
              <Text type="secondary" style={{ lineHeight: '22px' }}>
                {displayProfile.email}
              </Text>
            </div>
          </div>

          <Descriptions title="Account Information" column={1} bordered>
            <Descriptions.Item label="Email">{displayProfile.email}</Descriptions.Item>
            <Descriptions.Item label="Full Name">
              {displayProfile.fullName || <Text type="secondary">Not set</Text>}
            </Descriptions.Item>
            <Descriptions.Item label="Role">
              <RoleBadge role={displayProfile.role as 'admin' | 'developer' | 'coder'} />
            </Descriptions.Item>
            <Descriptions.Item label="Company ID">{displayProfile.companyId}</Descriptions.Item>
            <Descriptions.Item label="Environment Access">
              {displayProfile.environmentAccess?.length ? (
                <Space size={4} wrap>
                  {displayProfile.environmentAccess.map((env) => (
                    <EnvironmentBadge
                      key={env}
                      environmentId={env as any}
                    />
                  ))}
                </Space>
              ) : (
                <Text type="secondary">None</Text>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="MFA Status">
              {displayProfile.mfaEnabled ? (
                <Text type="success">Enabled</Text>
              ) : (
                <Text type="secondary">Not enabled</Text>
              )}
            </Descriptions.Item>
          </Descriptions>

          <Space wrap>
            <Button type="primary" icon={<EditOutlined />} onClick={handleEditProfile}>
              Edit Profile
            </Button>
            <Button icon={<LockOutlined />} onClick={() => setPasswordModalVisible(true)}>
              Change Password
            </Button>
          </Space>
        </Space>
      </Card>

      {/* Preferences Card */}
      <Card
        title={
          <Space>
            <GlobalOutlined />
            <span>Preferences</span>
          </Space>
        }
      >
        <Space direction="vertical" size="large" style={{ width: '100%' }}>
          <div>
            <Text strong style={{ display: 'block', marginBottom: 8 }}>Timezone</Text>
            <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
              Set your timezone for displaying dates and times throughout the portal.
              {context.companyTimezone && context.companyTimezone !== 'UTC' && (
                <span> Company default is <Text strong>{context.companyTimezone}</Text>.</span>
              )}
            </Text>
            <Space>
              <Select
                value={context.userTimezone || ''}
                onChange={async (value) => {
                  setSavingTimezone(true);
                  try {
                    // Handle "Automatic" option - detect browser timezone
                    let timezone = value || null;
                    if (value === '__auto__') {
                      timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
                    }
                    await setUserTimezone(timezone);
                    message.success('Timezone updated');
                  } catch {
                    message.error('Failed to update timezone');
                  } finally {
                    setSavingTimezone(false);
                  }
                }}
                loading={savingTimezone || timezoneLoading}
                style={{ width: 320 }}
                size="large"
                placeholder="Use company default"
                allowClear
              >
                <Select.Option key="__auto__" value="__auto__">
                  Automatic (detect from browser)
                </Select.Option>
                {getTimezoneOptions().map((tz) => (
                  <Select.Option key={tz.value} value={tz.value}>
                    {tz.label}
                  </Select.Option>
                ))}
              </Select>
              {isInherited && (
                <Tag color="blue">Using company default</Tag>
              )}
            </Space>
            <div style={{ marginTop: 8 }}>
              <Text type="secondary">
                Current: <Text strong>{displayName}</Text>
              </Text>
            </div>
          </div>
        </Space>
      </Card>

      {/* Edit Profile Modal */}
      <Modal
        title="Edit Profile"
        open={editModalVisible}
        onCancel={() => setEditModalVisible(false)}
        footer={null}
      >
        <Form
          form={editForm}
          layout="vertical"
          onFinish={handleSaveProfile}
          disabled={saving}
        >
          <Form.Item
            label="Full Name"
            name="fullName"
            rules={[
              { max: 100, message: 'Name must be less than 100 characters' },
            ]}
          >
            <Input placeholder="Enter your full name" size="large" />
          </Form.Item>

          <Form.Item
            label="Avatar URL"
            name="avatarUrl"
            rules={[
              { type: 'url', message: 'Please enter a valid URL' },
            ]}
          >
            <Input placeholder="https://github.com/your-username.png" size="large" />
          </Form.Item>

          <Form.Item style={{ marginBottom: 0 }}>
            <Space>
              <Button type="primary" htmlType="submit" loading={saving}>
                Save Changes
              </Button>
              <Button onClick={() => setEditModalVisible(false)}>
                Cancel
              </Button>
            </Space>
          </Form.Item>
        </Form>
      </Modal>

      {/* Change Password Modal */}
      <Modal
        title="Change Password"
        open={passwordModalVisible}
        onCancel={() => {
          setPasswordModalVisible(false);
          passwordForm.resetFields();
          setPasswordError(null);
          setPasswordSuccess(false);
        }}
        footer={null}
      >
        {/* Success State */}
        {passwordSuccess ? (
          <Result
            status="success"
            title="Password Changed Successfully"
            subTitle="A confirmation email has been sent to your email address."
            extra={[
              <Button
                type="primary"
                key="close"
                onClick={() => {
                  setPasswordModalVisible(false);
                  setPasswordSuccess(false);
                }}
              >
                Close
              </Button>,
            ]}
          />
        ) : (
        <Form
          form={passwordForm}
          layout="vertical"
          onFinish={handleChangePassword}
          disabled={saving}
        >
          {/* Error Alert */}
          {passwordError && (
            <Alert
              message="Error"
              description={passwordError}
              type="error"
              showIcon
              closable
              onClose={() => setPasswordError(null)}
              style={{ marginBottom: 16 }}
            />
          )}
          <Form.Item
            label="Current Password"
            name="currentPassword"
            rules={[
              { required: true, message: 'Please enter your current password' },
            ]}
          >
            <Input.Password placeholder="Enter current password" size="large" />
          </Form.Item>

          <Divider />

          <Form.Item
            label="New Password"
            name="newPassword"
            rules={[
              { required: true, message: 'Please enter a new password' },
              { validator: validatePassword },
            ]}
            validateTrigger={['onChange', 'onBlur']}
            hasFeedback
            extra={
              <Text type="secondary" style={{ fontSize: '12px' }}>
                Must be at least 8 characters with uppercase, lowercase, number, and special character
              </Text>
            }
          >
            <Input.Password placeholder="Enter new password" size="large" />
          </Form.Item>

          <Form.Item
            label="Confirm New Password"
            name="confirmPassword"
            dependencies={['newPassword']}
            rules={[
              { required: true, message: 'Please confirm your new password' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('newPassword') === value) {
                    return Promise.resolve();
                  }
                  return Promise.reject(new Error('Passwords do not match'));
                },
              }),
            ]}
            validateTrigger={['onChange', 'onBlur']}
            hasFeedback
          >
            <Input.Password placeholder="Confirm new password" size="large" />
          </Form.Item>

          <Form.Item style={{ marginBottom: 0 }}>
            <Space>
              <Button type="primary" htmlType="submit" loading={saving}>
                Change Password
              </Button>
              <Button onClick={() => {
                setPasswordModalVisible(false);
                passwordForm.resetFields();
                setPasswordError(null);
              }}>
                Cancel
              </Button>
            </Space>
          </Form.Item>
        </Form>
        )}
      </Modal>
    </Space>
  );
}
