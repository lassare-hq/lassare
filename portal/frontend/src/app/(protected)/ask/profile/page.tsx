/**
 * Ask Profile Page
 *
 * Feature 007: ASK_ONLY_MODE - Simplified profile for Ask product
 *
 * Shows:
 * - Personal info (name, email, avatar)
 * - Edit profile
 * - Change password
 * - MFA settings (moved from Security page)
 *
 * Hidden for Ask:
 * - Environment Access
 * - Company ID
 * - "Using company default" timezone text
 */

'use client';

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
  Spin,
  Divider,
  Alert,
  Result,
  Switch,
  QRCode,
} from 'antd';
import { App } from 'antd';
import {
  UserOutlined,
  EditOutlined,
  LockOutlined,
  SafetyOutlined,
  CheckCircleOutlined,
  ExclamationCircleOutlined,
  CopyOutlined,
  DownloadOutlined,
} from '@ant-design/icons';
import type { Rule } from 'antd/es/form';
import { useAuth } from '@/contexts/AuthContext';
import api from '@/services/api-client';

const { Title, Text, Paragraph } = Typography;

interface UserProfile {
  userId: string;
  email: string;
  fullName: string | null;
  avatarUrl: string | null;
  mfaEnabled: boolean;
}

interface MFASetupData {
  secretCode: string;
  qrCodeUrl: string;
  backupCodes: string[];
}

export default function AskProfilePage(): React.JSX.Element {
  const { message } = App.useApp();
  const { user, refreshUser } = useAuth();
  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [editModalVisible, setEditModalVisible] = useState(false);
  const [passwordModalVisible, setPasswordModalVisible] = useState(false);
  const [saving, setSaving] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState(false);
  const [editForm] = Form.useForm();
  const [passwordForm] = Form.useForm();

  // MFA state
  const [mfaEnabled, setMfaEnabled] = useState(false);
  const [mfaLoading, setMfaLoading] = useState(false);
  const [mfaSetupModalVisible, setMfaSetupModalVisible] = useState(false);
  const [mfaSetupData, setMfaSetupData] = useState<MFASetupData | null>(null);
  const [mfaVerifyCode, setMfaVerifyCode] = useState('');
  const [mfaVerifying, setMfaVerifying] = useState(false);
  const [mfaDisableModalVisible, setMfaDisableModalVisible] = useState(false);
  const [mfaDisablePassword, setMfaDisablePassword] = useState('');
  const [backupCodesModalVisible, setBackupCodesModalVisible] = useState(false);

  // Password validation
  const validatePassword = (_rule: Rule, value: string): Promise<void> => {
    if (!value) return Promise.reject('Password is required');
    if (value.length < 8) return Promise.reject('Password must be at least 8 characters');

    const hasUpperCase = /[A-Z]/.test(value);
    const hasLowerCase = /[a-z]/.test(value);
    const hasNumber = /[0-9]/.test(value);
    const hasSpecialChar = /[^A-Za-z0-9]/.test(value);

    if (!hasUpperCase) return Promise.reject('Must contain uppercase letter');
    if (!hasLowerCase) return Promise.reject('Must contain lowercase letter');
    if (!hasNumber) return Promise.reject('Must contain number');
    if (!hasSpecialChar) return Promise.reject('Must contain special character');

    return Promise.resolve();
  };

  useEffect(() => {
    fetchProfile();
    fetchMfaStatus();
  }, []);

  const fetchProfile = async () => {
    setLoading(true);
    try {
      const response = await api.get<UserProfile>('/users/me');
      setProfile(response.data);
    } catch (error) {
      console.error('Failed to fetch profile:', error);
      if (user) {
        setProfile({
          userId: user.userId,
          email: user.email,
          fullName: user.fullName || null,
          avatarUrl: user.avatarUrl || null,
          mfaEnabled: user.mfaEnabled || false,
        });
      }
    } finally {
      setLoading(false);
    }
  };

  const fetchMfaStatus = async () => {
    try {
      const cognitoToken = localStorage.getItem('cognitoAccessToken');
      if (cognitoToken) {
        const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/status`, {
          headers: { Authorization: `Bearer ${cognitoToken}` },
        });
        if (response.ok) {
          const data = await response.json();
          setMfaEnabled(data.mfaEnabled || false);
        }
      }
    } catch (error) {
      console.log('Could not fetch MFA status:', error);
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
      message.success('Profile updated');
      setEditModalVisible(false);
      await fetchProfile();
      if (refreshUser) await refreshUser();
    } catch (error: any) {
      message.error(error?.message || 'Failed to update profile');
    } finally {
      setSaving(false);
    }
  };

  const handleChangePassword = async (values: { currentPassword: string; newPassword: string; confirmPassword: string }) => {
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
      setPasswordError(error?.message || 'Failed to change password');
    } finally {
      setSaving(false);
    }
  };

  // MFA Setup
  const handleEnableMfa = async () => {
    setMfaLoading(true);
    try {
      const cognitoToken = localStorage.getItem('cognitoAccessToken');
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/setup`, {
        method: 'GET',
        headers: { Authorization: `Bearer ${cognitoToken}` },
      });
      if (response.ok) {
        const data = await response.json();
        setMfaSetupData(data);
        setMfaSetupModalVisible(true);
      } else {
        throw new Error('Failed to setup MFA');
      }
    } catch (error) {
      message.error('Failed to setup MFA. Please try again.');
    } finally {
      setMfaLoading(false);
    }
  };

  const handleVerifyMfa = async () => {
    if (mfaVerifyCode.length !== 6) {
      message.error('Please enter a 6-digit code');
      return;
    }

    setMfaVerifying(true);
    try {
      const cognitoToken = localStorage.getItem('cognitoAccessToken');
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/verify`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${cognitoToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ code: mfaVerifyCode }),
      });
      if (response.ok) {
        message.success('MFA enabled successfully');
        setMfaSetupModalVisible(false);
        setMfaVerifyCode('');
        setMfaEnabled(true);
        // Show backup codes if available
        if (mfaSetupData?.backupCodes && mfaSetupData.backupCodes.length > 0) {
          setBackupCodesModalVisible(true);
        } else {
          setMfaSetupData(null);
        }
      } else {
        const data = await response.json();
        message.error(data.detail || 'Invalid code. Please try again.');
      }
    } catch (error) {
      message.error('Failed to verify code. Please try again.');
    } finally {
      setMfaVerifying(false);
    }
  };

  const handleDisableMfa = async () => {
    if (!mfaDisablePassword) {
      message.error('Please enter your password');
      return;
    }

    setMfaVerifying(true);
    try {
      const cognitoToken = localStorage.getItem('cognitoAccessToken');
      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/disable`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${cognitoToken}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ password: mfaDisablePassword }),
      });
      if (response.ok) {
        message.success('MFA disabled');
        setMfaDisableModalVisible(false);
        setMfaDisablePassword('');
        setMfaEnabled(false);
      } else {
        const data = await response.json();
        message.error(data.detail || 'Invalid password. Please try again.');
      }
    } catch (error) {
      message.error('Failed to disable MFA. Please try again.');
    } finally {
      setMfaVerifying(false);
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '60px' }}>
        <Spin size="large" />
      </div>
    );
  }

  const displayProfile = profile || {
    userId: user?.userId || '',
    email: user?.email || '',
    fullName: user?.fullName || null,
    avatarUrl: user?.avatarUrl || null,
    mfaEnabled: false,
  };

  return (
    <div>
      <Space direction="vertical" size="large" style={{ width: '100%' }}>
        <div>
          <Title level={2} style={{ marginBottom: 8 }}>
            <UserOutlined style={{ marginRight: 12 }} />
            Profile
          </Title>
          <Paragraph type="secondary" style={{ fontSize: 16, margin: 0 }}>
            Manage your account settings
          </Paragraph>
        </div>

        {/* User Info Card */}
        <Card>
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
              <Avatar
                size={80}
                icon={<UserOutlined />}
                src={displayProfile.avatarUrl}
                style={{ backgroundColor: '#1890ff' }}
              />
              <div>
                <Title level={4} style={{ margin: 0 }}>
                  {displayProfile.fullName || displayProfile.email}
                </Title>
                <Text type="secondary">{displayProfile.email}</Text>
              </div>
            </div>

            <Descriptions column={1} bordered size="small">
              <Descriptions.Item label="Email">{displayProfile.email}</Descriptions.Item>
              <Descriptions.Item label="Full Name">
                {displayProfile.fullName || <Text type="secondary">Not set</Text>}
              </Descriptions.Item>
            </Descriptions>

            <Space wrap>
              <Button icon={<EditOutlined />} onClick={handleEditProfile}>
                Edit Profile
              </Button>
              <Button icon={<LockOutlined />} onClick={() => setPasswordModalVisible(true)}>
                Change Password
              </Button>
            </Space>
          </Space>
        </Card>

        {/* Security Card (MFA) */}
        <Card
          title={
            <Space>
              <SafetyOutlined />
              <span>Security</span>
            </Space>
          }
        >
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div>
                <Text strong>Two-Factor Authentication</Text>
                <br />
                <Text type="secondary">
                  Add an extra layer of security to your account
                </Text>
              </div>
              <Space>
                {mfaEnabled ? (
                  <CheckCircleOutlined style={{ color: '#52c41a', fontSize: 20 }} />
                ) : (
                  <ExclamationCircleOutlined style={{ color: '#faad14', fontSize: 20 }} />
                )}
                <Text>{mfaEnabled ? 'Enabled' : 'Disabled'}</Text>
              </Space>
            </div>

            {mfaEnabled ? (
              <Button danger onClick={() => setMfaDisableModalVisible(true)}>
                Disable MFA
              </Button>
            ) : (
              <Button type="primary" onClick={handleEnableMfa} loading={mfaLoading}>
                Enable MFA
              </Button>
            )}
          </Space>
        </Card>

        {/* Edit Profile Modal */}
        <Modal
          title="Edit Profile"
          open={editModalVisible}
          onCancel={() => setEditModalVisible(false)}
          footer={null}
        >
          <Form form={editForm} layout="vertical" onFinish={handleSaveProfile} disabled={saving}>
            <Form.Item
              label="Full Name"
              name="fullName"
              rules={[{ max: 100, message: 'Name must be less than 100 characters' }]}
            >
              <Input placeholder="Enter your full name" size="large" />
            </Form.Item>
            <Form.Item
              label="Avatar URL"
              name="avatarUrl"
              rules={[{ type: 'url', message: 'Please enter a valid URL' }]}
            >
              <Input placeholder="https://github.com/your-username.png" size="large" />
            </Form.Item>
            <Form.Item style={{ marginBottom: 0 }}>
              <Space>
                <Button type="primary" htmlType="submit" loading={saving}>
                  Save Changes
                </Button>
                <Button onClick={() => setEditModalVisible(false)}>Cancel</Button>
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
          {passwordSuccess ? (
            <Result
              status="success"
              title="Password Changed"
              subTitle="A confirmation email has been sent."
              extra={
                <Button type="primary" onClick={() => {
                  setPasswordModalVisible(false);
                  setPasswordSuccess(false);
                }}>
                  Close
                </Button>
              }
            />
          ) : (
            <Form form={passwordForm} layout="vertical" onFinish={handleChangePassword} disabled={saving}>
              {passwordError && (
                <Alert
                  type="error"
                  message={passwordError}
                  showIcon
                  closable
                  onClose={() => setPasswordError(null)}
                  style={{ marginBottom: 16 }}
                />
              )}
              <Form.Item
                label="Current Password"
                name="currentPassword"
                rules={[{ required: true, message: 'Required' }]}
              >
                <Input.Password placeholder="Enter current password" size="large" />
              </Form.Item>
              <Divider />
              <Form.Item
                label="New Password"
                name="newPassword"
                rules={[{ required: true }, { validator: validatePassword }]}
                extra={<Text type="secondary" style={{ fontSize: 12 }}>8+ chars, uppercase, lowercase, number, special char</Text>}
              >
                <Input.Password placeholder="Enter new password" size="large" />
              </Form.Item>
              <Form.Item
                label="Confirm New Password"
                name="confirmPassword"
                dependencies={['newPassword']}
                rules={[
                  { required: true, message: 'Required' },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue('newPassword') === value) return Promise.resolve();
                      return Promise.reject(new Error('Passwords do not match'));
                    },
                  }),
                ]}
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

        {/* MFA Setup Modal */}
        <Modal
          title="Enable Two-Factor Authentication"
          open={mfaSetupModalVisible}
          onCancel={() => {
            setMfaSetupModalVisible(false);
            setMfaSetupData(null);
            setMfaVerifyCode('');
          }}
          footer={null}
        >
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            <Alert
              type="info"
              showIcon
              message="Scan the QR code with your authenticator app"
              description="Use Google Authenticator, Authy, or any TOTP app."
            />
            {mfaSetupData && (
              <div style={{ textAlign: 'center' }}>
                <div style={{ background: '#fff', padding: 24, borderRadius: 8, display: 'inline-block', border: '1px solid #f0f0f0' }}>
                  <QRCode value={mfaSetupData.qrCodeUrl} size={200} />
                </div>
                <Paragraph type="secondary" style={{ marginTop: 16 }}>
                  Can't scan? Enter this code manually:
                </Paragraph>
                <Input
                  value={mfaSetupData.secretCode}
                  readOnly
                  style={{ maxWidth: 300, margin: '0 auto', fontFamily: 'monospace' }}
                  addonAfter={
                    <CopyOutlined
                      style={{ cursor: 'pointer' }}
                      onClick={() => {
                        navigator.clipboard.writeText(mfaSetupData.secretCode);
                        message.success('Copied to clipboard');
                      }}
                    />
                  }
                />
              </div>
            )}
            <div>
              <Text strong>Enter verification code:</Text>
              <Input
                value={mfaVerifyCode}
                onChange={(e) => setMfaVerifyCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                placeholder="000000"
                maxLength={6}
                size="large"
                style={{ marginTop: 8, textAlign: 'center', letterSpacing: 8 }}
              />
            </div>
            <Button
              type="primary"
              block
              size="large"
              onClick={handleVerifyMfa}
              loading={mfaVerifying}
              disabled={mfaVerifyCode.length !== 6}
            >
              Verify and Enable
            </Button>
          </Space>
        </Modal>

        {/* MFA Backup Codes Modal */}
        <Modal
          title="Save Your Backup Codes"
          open={backupCodesModalVisible}
          onCancel={() => {
            setBackupCodesModalVisible(false);
            setMfaSetupData(null);
          }}
          footer={[
            <Button
              key="download"
              icon={<DownloadOutlined />}
              onClick={() => {
                if (!mfaSetupData?.backupCodes) return;
                const content = `Lassare MFA Backup Codes\n\nGenerated: ${new Date().toISOString()}\n\n${mfaSetupData.backupCodes.join('\n')}\n\nKeep these codes in a safe place. Each code can only be used once.`;
                const blob = new Blob([content], { type: 'text/plain' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `lassare-mfa-backup-codes-${Date.now()}.txt`;
                a.click();
                URL.revokeObjectURL(url);
                message.success('Backup codes downloaded');
              }}
            >
              Download Codes
            </Button>,
            <Button
              key="done"
              type="primary"
              onClick={() => {
                setBackupCodesModalVisible(false);
                setMfaSetupData(null);
              }}
            >
              I've Saved My Codes
            </Button>,
          ]}
        >
          <Alert
            type="warning"
            showIcon
            message="Important: Save these backup codes"
            description="Each code can only be used once. Keep them safe in case you lose access to your authenticator app."
            style={{ marginBottom: 16 }}
          />
          <div
            style={{
              background: '#f5f5f5',
              padding: 16,
              borderRadius: 4,
              fontFamily: 'monospace',
              fontSize: 14,
            }}
          >
            {mfaSetupData?.backupCodes?.map((code, index) => (
              <div key={index} style={{ marginBottom: 8 }}>
                {code}
              </div>
            ))}
          </div>
        </Modal>

        {/* MFA Disable Modal */}
        <Modal
          title="Disable Two-Factor Authentication"
          open={mfaDisableModalVisible}
          onCancel={() => {
            setMfaDisableModalVisible(false);
            setMfaDisablePassword('');
          }}
          footer={null}
        >
          <Space direction="vertical" size="large" style={{ width: '100%' }}>
            <Alert
              type="warning"
              showIcon
              message="This will reduce your account security"
              description="Enter your password to confirm disabling MFA."
            />
            <div>
              <Text strong>Your password:</Text>
              <Input.Password
                value={mfaDisablePassword}
                onChange={(e) => setMfaDisablePassword(e.target.value)}
                placeholder="Enter your password"
                size="large"
                style={{ marginTop: 8 }}
              />
            </div>
            <Button
              danger
              block
              size="large"
              onClick={handleDisableMfa}
              loading={mfaVerifying}
              disabled={!mfaDisablePassword}
            >
              Disable MFA
            </Button>
          </Space>
        </Modal>
      </Space>
    </div>
  );
}
