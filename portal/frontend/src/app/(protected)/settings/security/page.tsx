/**
 * Security Settings Page
 *
 * MFA setup page with QR code scanning
 *
 * Features:
 * - Enable/disable TOTP MFA
 * - QR code for authenticator app setup
 * - Manual entry code for apps without camera
 * - TOTP verification (6-digit code)
 * - Backup codes display and download
 * - Test MFA before enabling
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Typography,
  Card,
  Space,
  Button,
  Input,
  Alert,
  Steps,
  Divider,
  Tag,
  Spin,
  App,
  Modal,
} from 'antd';
import {
  LockOutlined,
  QrcodeOutlined,
  SafetyOutlined,
  CheckCircleOutlined,
  WarningOutlined,
  CopyOutlined,
  DownloadOutlined,
} from '@ant-design/icons';
import { useRouter } from 'next/navigation';
import { QRCodeCanvas } from 'qrcode.react';

const { Title, Text, Paragraph } = Typography;

interface MFASetupData {
  secretCode: string;
  qrCodeUrl: string;
  backupCodes: string[];
}

export default function SecuritySettingsPage(): React.JSX.Element {
  const router = useRouter();
  const { message, modal } = App.useApp();
  const [loading, setLoading] = useState(false);
  const [mfaEnabled, setMfaEnabled] = useState(false);
  const [checkingStatus, setCheckingStatus] = useState(true);
  const [setupStep, setSetupStep] = useState(0); // 0: disabled, 1: setup, 2: verify, 3: complete
  const [setupData, setSetupData] = useState<MFASetupData | null>(null);
  const [verificationCode, setVerificationCode] = useState('');
  const [backupCodesModalVisible, setBackupCodesModalVisible] = useState(false);
  const [disableModalVisible, setDisableModalVisible] = useState(false);
  const [disablePassword, setDisablePassword] = useState('');
  const [disabling, setDisabling] = useState(false);

  // Check MFA status on mount
  useEffect(() => {
    checkMFAStatus();
  }, []);

  const checkMFAStatus = async () => {
    setCheckingStatus(true);
    try {
      // Use cognitoAccessToken for MFA operations (direct Cognito API calls)
      const token = localStorage.getItem('cognitoAccessToken');
      if (!token) {
        // User needs to re-login to get cognitoAccessToken
        console.log('No cognitoAccessToken found - user may need to re-login');
        setCheckingStatus(false);
        return;
      }

      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/status`, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (response.ok) {
        const data = await response.json();
        setMfaEnabled(data.mfaEnabled);
        setSetupStep(data.mfaEnabled ? 3 : 0);
      } else {
        // MFA endpoints not yet implemented or returning error - show disabled state
        // Don't redirect to login even on 401 since MFA is optional feature
        console.log('MFA feature not yet available (status:', response.status, ')');
        setMfaEnabled(false);
        setSetupStep(0);
      }
    } catch (error) {
      console.error('Failed to check MFA status:', error);
      // Don't show error for feature not yet implemented
      setMfaEnabled(false);
      setSetupStep(0);
    } finally {
      setCheckingStatus(false);
    }
  };

  const startMFASetup = async () => {
    setLoading(true);
    try {
      // Use cognitoAccessToken for MFA operations (direct Cognito API calls)
      const token = localStorage.getItem('cognitoAccessToken');
      if (!token) {
        message.error('Please sign out and sign in again to enable MFA');
        setLoading(false);
        return;
      }

      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/setup`, {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });

      if (response.ok) {
        const data = await response.json();
        setSetupData(data);
        setSetupStep(1);
        message.success('MFA setup started');
      } else if (response.status === 409) {
        message.warning('MFA is already enabled for your account');
        await checkMFAStatus();
      } else if (response.status === 401) {
        router.push('/auth/signin');
      } else if (response.status === 404) {
        message.info('MFA feature is not yet available. Please check back later.');
      } else {
        const errorData = await response.json();
        message.error(errorData.detail || 'Failed to start MFA setup');
      }
    } catch (error) {
      console.error('Failed to start MFA setup:', error);
      message.info('MFA feature is not yet available');
    } finally {
      setLoading(false);
    }
  };

  const verifyAndEnableMFA = async () => {
    if (!verificationCode || verificationCode.length !== 6) {
      message.error('Please enter a valid 6-digit code');
      return;
    }

    setLoading(true);
    try {
      // Use cognitoAccessToken for MFA operations (direct Cognito API calls)
      const token = localStorage.getItem('cognitoAccessToken');
      if (!token) {
        message.error('Please sign out and sign in again to enable MFA');
        setLoading(false);
        return;
      }

      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/verify`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ code: verificationCode }),
      });

      if (response.ok) {
        setSetupStep(3);
        setMfaEnabled(true);
        setBackupCodesModalVisible(true); // Show backup codes
        message.success('MFA enabled successfully!');
      } else if (response.status === 400) {
        message.error('Invalid code. Please try again.');
        setVerificationCode('');
      } else if (response.status === 401) {
        router.push('/auth/signin');
      } else {
        const errorData = await response.json();
        message.error(errorData.detail || 'Failed to verify MFA code');
      }
    } catch (error) {
      console.error('Failed to verify MFA:', error);
      message.error('Failed to verify MFA code');
    } finally {
      setLoading(false);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    message.success('Copied to clipboard');
  };

  const downloadBackupCodes = () => {
    if (!setupData?.backupCodes) return;

    const content = `Lassare MFA Backup Codes\n\nGenerated: ${new Date().toISOString()}\n\n${setupData.backupCodes.join('\n')}\n\nKeep these codes in a safe place. Each code can only be used once.`;
    const blob = new Blob([content], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `lassare-mfa-backup-codes-${Date.now()}.txt`;
    a.click();
    URL.revokeObjectURL(url);
    message.success('Backup codes downloaded');
  };

  const cancelSetup = () => {
    setSetupStep(0);
    setSetupData(null);
    setVerificationCode('');
  };

  const openDisableModal = () => {
    setDisablePassword('');
    setDisableModalVisible(true);
  };

  const handleDisableMFA = async () => {
    if (!disablePassword) {
      message.error('Please enter your password');
      return;
    }

    setDisabling(true);
    try {
      const token = localStorage.getItem('cognitoAccessToken');
      if (!token) {
        message.error('Please sign out and sign in again to disable MFA');
        return;
      }

      const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL}/v1/auth/mfa/disable`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ password: disablePassword }),
      });

      if (response.ok) {
        setMfaEnabled(false);
        setSetupStep(0);
        setDisableModalVisible(false);
        message.success('MFA has been disabled');
      } else if (response.status === 401) {
        const errorData = await response.json();
        message.error(errorData.detail || 'Invalid password. Please try again.');
        setDisablePassword('');
      } else {
        const errorData = await response.json();
        message.error(errorData.detail || 'Failed to disable MFA');
      }
    } catch (error) {
      console.error('Failed to disable MFA:', error);
      message.error('Failed to disable MFA');
    } finally {
      setDisabling(false);
    }
  };

  if (checkingStatus) {
    return (
      <div style={{ textAlign: 'center', padding: '100px 0' }}>
        <Spin size="large" />
        <Paragraph type="secondary" style={{ marginTop: 16 }}>
          Loading security settings...
        </Paragraph>
      </div>
    );
  }

  return (
    <Space direction="vertical" size="large" style={{ width: '100%', maxWidth: 800 }}>
      <div>
        <Title level={2}>
          <LockOutlined /> Security Settings
        </Title>
        <Text type="secondary">Protect your account with two-factor authentication</Text>
      </div>

      {/* MFA Status Card */}
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <Title level={4} style={{ margin: 0 }}>
                Two-Factor Authentication (TOTP)
              </Title>
              <Text type="secondary">Add an extra layer of security to your account</Text>
            </div>
            <Tag color={mfaEnabled ? 'success' : 'default'} icon={mfaEnabled ? <CheckCircleOutlined /> : null}>
              {mfaEnabled ? 'Enabled' : 'Disabled'}
            </Tag>
          </div>

          {mfaEnabled && setupStep === 3 && (
            <>
              <Alert
                message="MFA is active"
                description="Your account is protected with two-factor authentication. You'll need your authenticator app code when signing in."
                type="success"
                showIcon
                icon={<SafetyOutlined />}
              />
              <Button danger onClick={openDisableModal} loading={loading}>
                Disable Two-Factor Authentication
              </Button>
            </>
          )}

          {!mfaEnabled && setupStep === 0 && (
            <>
              <Alert
                message="Recommended security measure"
                description="Enable MFA to protect your account from unauthorized access. You'll use an authenticator app (Google Authenticator, Authy, 1Password, etc.) to generate codes."
                type="info"
                showIcon
                icon={<WarningOutlined />}
              />
              <Button type="primary" size="large" icon={<SafetyOutlined />} onClick={startMFASetup} loading={loading}>
                Enable Two-Factor Authentication
              </Button>
            </>
          )}
        </Space>
      </Card>

      {/* Setup Flow */}
      {setupStep >= 1 && setupStep < 3 && setupData && (
        <Card>
          <Steps
            current={setupStep - 1}
            items={[
              { title: 'Scan QR Code', icon: <QrcodeOutlined /> },
              { title: 'Verify Code', icon: <SafetyOutlined /> },
            ]}
            style={{ marginBottom: 32 }}
          />

          {setupStep === 1 && (
            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <div style={{ textAlign: 'center' }}>
                <Title level={4}>Scan this QR code with your authenticator app</Title>
                <Paragraph type="secondary">
                  Use Google Authenticator, Authy, 1Password, or any TOTP-compatible app
                </Paragraph>

                <div style={{ background: '#fff', padding: 24, borderRadius: 8, display: 'inline-block' }}>
                  <QRCodeCanvas value={setupData.qrCodeUrl} size={200} level="H" />
                </div>
              </div>

              <Divider>Or enter manually</Divider>

              <div>
                <Paragraph>
                  <strong>Secret Code:</strong>
                </Paragraph>
                <Input
                  value={setupData.secretCode}
                  readOnly
                  size="large"
                  addonAfter={
                    <CopyOutlined
                      style={{ cursor: 'pointer' }}
                      onClick={() => copyToClipboard(setupData.secretCode)}
                    />
                  }
                />
              </div>

              <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
                <Button onClick={cancelSetup}>Cancel</Button>
                <Button type="primary" onClick={() => setSetupStep(2)}>
                  Next: Verify Code
                </Button>
              </div>
            </Space>
          )}

          {setupStep === 2 && (
            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <div style={{ textAlign: 'center' }}>
                <Title level={4}>Enter the 6-digit code from your authenticator app</Title>
                <Paragraph type="secondary">
                  Open your authenticator app and enter the 6-digit code for Lassare
                </Paragraph>

                <Input
                  placeholder="000000"
                  value={verificationCode}
                  onChange={(e) => setVerificationCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  size="large"
                  maxLength={6}
                  style={{ fontSize: 24, textAlign: 'center', letterSpacing: 8, maxWidth: 200, margin: '0 auto' }}
                  onPressEnter={verifyAndEnableMFA}
                />
              </div>

              <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
                <Button onClick={() => setSetupStep(1)}>Back</Button>
                <Button type="primary" onClick={verifyAndEnableMFA} loading={loading}>
                  Verify and Enable MFA
                </Button>
              </div>
            </Space>
          )}
        </Card>
      )}

      {/* Backup Codes Modal */}
      <Modal
        title="Save Your Backup Codes"
        open={backupCodesModalVisible}
        onOk={() => setBackupCodesModalVisible(false)}
        onCancel={() => setBackupCodesModalVisible(false)}
        width={600}
        footer={[
          <Button key="download" icon={<DownloadOutlined />} onClick={downloadBackupCodes}>
            Download Codes
          </Button>,
          <Button key="close" type="primary" onClick={() => setBackupCodesModalVisible(false)}>
            I've Saved My Codes
          </Button>,
        ]}
      >
        <Alert
          message="Important: Save these backup codes"
          description="Each code can only be used once. Keep them in a safe place in case you lose access to your authenticator app."
          type="warning"
          showIcon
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
          {setupData?.backupCodes.map((code, index) => (
            <div key={index} style={{ marginBottom: 8 }}>
              {code}
            </div>
          ))}
        </div>
      </Modal>

      {/* Disable MFA Modal - requires password verification */}
      <Modal
        title="Disable Two-Factor Authentication"
        open={disableModalVisible}
        onCancel={() => !disabling && setDisableModalVisible(false)}
        footer={[
          <Button key="cancel" onClick={() => setDisableModalVisible(false)} disabled={disabling}>
            Cancel
          </Button>,
          <Button
            key="disable"
            danger
            type="primary"
            onClick={handleDisableMFA}
            loading={disabling}
            disabled={!disablePassword}
          >
            Disable MFA
          </Button>,
        ]}
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Alert
            message="Security Verification Required"
            description="For your security, please enter your password to confirm you want to disable MFA."
            type="warning"
            showIcon
            icon={<WarningOutlined />}
          />

          <div>
            <Text strong style={{ display: 'block', marginBottom: 8 }}>
              Enter your password to confirm:
            </Text>
            <Input.Password
              placeholder="Enter your password"
              value={disablePassword}
              onChange={(e) => setDisablePassword(e.target.value)}
              onPressEnter={() => disablePassword && handleDisableMFA()}
              size="large"
              autoFocus
              disabled={disabling}
            />
          </div>

          <Text type="secondary" style={{ fontSize: 12 }}>
            After disabling MFA, you won't need to enter a verification code when signing in.
            You can re-enable MFA at any time.
          </Text>
        </Space>
      </Modal>

      {/* Info Cards */}
      <Card title="How Two-Factor Authentication Works">
        <Space direction="vertical" size="small">
          <Paragraph>
            <strong>1. You sign in</strong> - Enter your email and password as usual
          </Paragraph>
          <Paragraph>
            <strong>2. Enter your code</strong> - Open your authenticator app and enter the 6-digit code
          </Paragraph>
          <Paragraph>
            <strong>3. Access granted</strong> - Your account is now protected with an additional security layer
          </Paragraph>
        </Space>
      </Card>

      <Card title="Supported Authenticator Apps">
        <Space wrap>
          <Tag>Google Authenticator</Tag>
          <Tag>Authy</Tag>
          <Tag>1Password</Tag>
          <Tag>Microsoft Authenticator</Tag>
          <Tag>Any TOTP app</Tag>
        </Space>
      </Card>
    </Space>
  );
}
