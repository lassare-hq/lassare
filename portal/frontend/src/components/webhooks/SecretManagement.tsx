/**
 * Secret Management Component
 *
 * UI for managing webhook secrets with generate/provide choice.
 *
 * Features:
 * - Shared secret mode: Generate or provide custom secret
 * - Separate credentials mode: Outbound auth + inbound callback secret
 * - Minimum 32 character validation for custom secrets
 * - Copy button for generated secrets
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Form,
  Radio,
  Input,
  Button,
  Space,
  Typography,
  Alert,
  Select,
  Card,
  Divider,
  App,
} from 'antd';
import {
  CopyOutlined,
  LockOutlined,
  ReloadOutlined,
  SafetyOutlined,
} from '@ant-design/icons';
import type { WebhookAuthMode, OutboundAuthType } from '@/types/webhook';

const { Text, Title } = Typography;
const { Option } = Select;
const { TextArea } = Input;

interface SecretManagementProps {
  authMode: WebhookAuthMode;
  onAuthModeChange?: (mode: WebhookAuthMode) => void;
  // Outbound auth (for sending requests to external system)
  outboundAuthType?: OutboundAuthType;
  outboundAuthValue?: string;
  outboundAuthHeader?: string;
  onOutboundAuthChange?: (type: OutboundAuthType, value?: string, header?: string) => void;
  // Inbound callback secret (for receiving callbacks)
  callbackSecret?: string;
  onCallbackSecretChange?: (secret: string) => void;
  // Control visibility
  showOutbound?: boolean;
  showInbound?: boolean;
  // Secret copy and regenerate tracking
  onSecretCopied?: (secretType: 'outbound' | 'callback') => void;
  onSecretRegenerated?: (secretType: 'outbound' | 'callback') => void;
}

export default function SecretManagement({
  authMode,
  onAuthModeChange,
  outboundAuthType = 'hmac',
  outboundAuthValue = '',
  outboundAuthHeader = 'X-Signature',
  onOutboundAuthChange,
  callbackSecret = '',
  onCallbackSecretChange,
  showOutbound = true,
  showInbound = true,
  onSecretCopied,
  onSecretRegenerated,
}: SecretManagementProps): React.JSX.Element {
  const { message } = App.useApp();

  // Check if secrets are redacted (backend returns "***REDACTED***" for security)
  const isOutboundRedacted = outboundAuthValue === "***REDACTED***";
  const isCallbackRedacted = callbackSecret === "***REDACTED***";

  // Outbound secret mode and values
  const [outboundSecretMode, setOutboundSecretMode] = useState<'generate' | 'provide'>('provide');
  const [generatedOutboundSecret, setGeneratedOutboundSecret] = useState<string>('');
  const [customOutboundSecret, setCustomOutboundSecret] = useState<string>('');

  // Callback secret mode and values (for separate credentials mode)
  const [callbackSecretMode, setCallbackSecretMode] = useState<'generate' | 'provide'>('provide');
  const [generatedCallbackSecret, setGeneratedCallbackSecret] = useState<string>('');
  const [customCallbackSecret, setCustomCallbackSecret] = useState<string>('');

  // Sync state when props change (when loading existing webhook)
  useEffect(() => {
    if (isOutboundRedacted) {
      // Existing webhook with redacted secret
      setOutboundSecretMode('generate');
      setGeneratedOutboundSecret('(configured - hidden for security)');
    } else if (outboundAuthValue && outboundAuthValue.length > 0) {
      // New webhook with generated secret
      setOutboundSecretMode('generate');
      setGeneratedOutboundSecret(outboundAuthValue);
    } else {
      // No secret yet
      setOutboundSecretMode('provide');
      setGeneratedOutboundSecret('');
    }
  }, [outboundAuthValue, isOutboundRedacted]);

  useEffect(() => {
    if (isCallbackRedacted) {
      // Existing webhook with redacted secret
      setCallbackSecretMode('generate');
      setGeneratedCallbackSecret('(configured - hidden for security)');
    } else if (callbackSecret && callbackSecret.length > 0) {
      // New webhook with generated secret
      setCallbackSecretMode('generate');
      setGeneratedCallbackSecret(callbackSecret);
    } else {
      // No secret yet
      setCallbackSecretMode('provide');
      setGeneratedCallbackSecret('');
    }
  }, [callbackSecret, isCallbackRedacted]);

  // Generate a secure random secret (64 characters hex)
  const generateSecret = (): string => {
    const array = new Uint8Array(32);
    crypto.getRandomValues(array);
    return Array.from(array, byte => byte.toString(16).padStart(2, '0')).join('');
  };

  // Generate outbound secret on mount if in generate mode
  useEffect(() => {
    if (outboundSecretMode === 'generate' && !generatedOutboundSecret) {
      const secret = generateSecret();
      setGeneratedOutboundSecret(secret);
      if (onOutboundAuthChange) {
        onOutboundAuthChange(outboundAuthType, secret, outboundAuthHeader);
      }
    }
  }, [outboundSecretMode]);

  // Generate callback secret on mount if in generate mode
  useEffect(() => {
    if (callbackSecretMode === 'generate' && !generatedCallbackSecret && authMode === 'separate_credentials') {
      const secret = generateSecret();
      setGeneratedCallbackSecret(secret);
      if (onCallbackSecretChange) {
        onCallbackSecretChange(secret);
      }
    }
  }, [callbackSecretMode, authMode]);

  const handleCopySecret = (secret: string, label: string, secretType?: 'outbound' | 'callback') => {
    navigator.clipboard.writeText(secret);
    message.success(`${label} copied to clipboard`);
    // Notify parent that secret was copied
    if (onSecretCopied && secretType) {
      onSecretCopied(secretType);
    }
  };

  const handleRegenerateOutbound = () => {
    const newSecret = generateSecret();
    setGeneratedOutboundSecret(newSecret);
    if (onOutboundAuthChange) {
      onOutboundAuthChange(outboundAuthType, newSecret, outboundAuthHeader);
    }
    // Notify parent that secret was regenerated (needs to be copied again)
    if (onSecretRegenerated) {
      onSecretRegenerated('outbound');
    }
    message.success('New outbound secret generated');
  };

  const handleRegenerateCallback = () => {
    const newSecret = generateSecret();
    setGeneratedCallbackSecret(newSecret);
    if (onCallbackSecretChange) {
      onCallbackSecretChange(newSecret);
    }
    // Notify parent that secret was regenerated (needs to be copied again)
    if (onSecretRegenerated) {
      onSecretRegenerated('callback');
    }
    message.success('New callback secret generated');
  };

  const handleOutboundSecretModeChange = (mode: 'generate' | 'provide') => {
    setOutboundSecretMode(mode);
    if (mode === 'generate') {
      const secret = generateSecret();
      setGeneratedOutboundSecret(secret);
      if (onOutboundAuthChange) {
        onOutboundAuthChange(outboundAuthType, secret, outboundAuthHeader);
      }
    } else {
      if (onOutboundAuthChange) {
        onOutboundAuthChange(outboundAuthType, customOutboundSecret, outboundAuthHeader);
      }
    }
  };

  const handleCallbackSecretModeChange = (mode: 'generate' | 'provide') => {
    setCallbackSecretMode(mode);
    if (mode === 'generate') {
      const secret = generateSecret();
      setGeneratedCallbackSecret(secret);
      if (onCallbackSecretChange) {
        onCallbackSecretChange(secret);
      }
    } else {
      if (onCallbackSecretChange) {
        onCallbackSecretChange(customCallbackSecret);
      }
    }
  };

  const handleCustomOutboundSecretChange = (value: string) => {
    setCustomOutboundSecret(value);
    if (onOutboundAuthChange) {
      onOutboundAuthChange(outboundAuthType, value, outboundAuthHeader);
    }
  };

  const handleCustomCallbackSecretChange = (value: string) => {
    setCustomCallbackSecret(value);
    if (onCallbackSecretChange) {
      onCallbackSecretChange(value);
    }
  };

  const handleOutboundAuthTypeChange = (type: OutboundAuthType) => {
    if (onOutboundAuthChange) {
      const currentSecret = outboundSecretMode === 'generate' ? generatedOutboundSecret : customOutboundSecret;
      onOutboundAuthChange(type, currentSecret, outboundAuthHeader);
    }
  };

  const handleOutboundAuthHeaderChange = (header: string) => {
    if (onOutboundAuthChange) {
      const currentSecret = outboundSecretMode === 'generate' ? generatedOutboundSecret : customOutboundSecret;
      onOutboundAuthChange(outboundAuthType, currentSecret, header);
    }
  };

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {/* Authentication Mode Selection */}
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Title level={5}>
              <LockOutlined /> Authentication Mode
            </Title>
            <Text type="secondary">
              Choose how to authenticate webhook requests
            </Text>
          </div>

          <Radio.Group
            value={authMode}
            onChange={(e) => onAuthModeChange?.(e.target.value)}
            style={{ width: '100%' }}
          >
            <Space direction="vertical" size="middle" style={{ width: '100%' }}>
              <div style={{ display: 'flex', alignItems: 'flex-start' }}>
                <Radio value="shared_secret" style={{ marginTop: '4px' }} />
                <div style={{ marginLeft: '8px' }}>
                  <div><Text strong>Shared Secret (Recommended)</Text></div>
                  <div><Text type="secondary" style={{ fontSize: '11px' }}>Use the same secret for both outbound and inbound</Text></div>
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'flex-start' }}>
                <Radio value="separate_credentials" style={{ marginTop: '4px' }} />
                <div style={{ marginLeft: '8px' }}>
                  <div><Text strong>Separate Credentials (Advanced)</Text></div>
                  <div><Text type="secondary" style={{ fontSize: '11px' }}>Different authentication for outbound and inbound</Text></div>
                </div>
              </div>
            </Space>
          </Radio.Group>
        </Space>
      </Card>

      {/* Outbound Authentication Configuration */}
      {showOutbound && (
        <Card>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div>
              <Title level={5}>
                <SafetyOutlined /> Outbound Authentication
              </Title>
              <Text type="secondary">
                Authentication for requests sent to external webhook URL
              </Text>
            </div>

            {authMode === 'separate_credentials' && (
              <>
                <Form.Item label="Authentication Type" style={{ marginBottom: 8 }}>
                  <Select
                    value={outboundAuthType}
                    onChange={handleOutboundAuthTypeChange}
                    style={{ width: '100%' }}
                  >
                    <Option value="none">None (Not recommended)</Option>
                    <Option value="api_key">API Key</Option>
                    <Option value="bearer_token">Bearer Token</Option>
                    <Option value="hmac">HMAC Signature (Recommended)</Option>
                  </Select>
                </Form.Item>

                {outboundAuthType !== 'none' && (
                  <Form.Item label="Header Name" style={{ marginBottom: 8 }}>
                    <Input
                      value={outboundAuthHeader}
                      onChange={(e) => handleOutboundAuthHeaderChange(e.target.value)}
                      placeholder="e.g., X-Signature, Authorization"
                    />
                  </Form.Item>
                )}
              </>
            )}

            {(authMode === 'shared_secret' || (authMode === 'separate_credentials' && outboundAuthType !== 'none')) && (
              <>
                <Radio.Group
                  value={outboundSecretMode}
                  onChange={(e) => handleOutboundSecretModeChange(e.target.value)}
                >
                  <Space direction="vertical">
                    <div style={{ display: 'flex', alignItems: 'center' }}>
                      <Radio value="provide" style={{ marginTop: '4px' }} />
                      <Text style={{ marginLeft: '8px' }}>Provide your secret</Text>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center' }}>
                      <Radio value="generate" style={{ marginTop: '4px' }} />
                      <Text style={{ marginLeft: '8px' }}>Generate new secret</Text>
                    </div>
                  </Space>
                </Radio.Group>

                {outboundSecretMode === 'generate' ? (
                  <Space direction="vertical" size="small" style={{ width: '100%' }}>
                    {isOutboundRedacted ? (
                      <Alert
                        message="Secret Configured"
                        description="A secret is configured but hidden for security. Click regenerate to create a new one."
                        type="info"
                        showIcon
                      />
                    ) : (
                      <Alert
                        message="Secret Generated"
                        description="Copy this secret and store it securely. You won't be able to see it again."
                        type="success"
                        showIcon
                      />
                    )}
                    <Input.Password
                      value={generatedOutboundSecret}
                      readOnly
                      disabled={isOutboundRedacted}
                    />
                    <Space style={{ marginTop: 8 }}>
                      {!isOutboundRedacted && (
                        <Button
                          type="primary"
                          icon={<CopyOutlined />}
                          onClick={() => handleCopySecret(generatedOutboundSecret, 'Outbound secret', 'outbound')}
                        >
                          Copy Secret
                        </Button>
                      )}
                      <Button
                        icon={<ReloadOutlined />}
                        onClick={handleRegenerateOutbound}
                      >
                        Regenerate
                      </Button>
                    </Space>
                  </Space>
                ) : (
                  <Space direction="vertical" size="small" style={{ width: '100%' }}>
                    <Alert
                      message="Minimum 32 characters required"
                      type="info"
                      showIcon
                    />
                    <TextArea
                      value={customOutboundSecret}
                      onChange={(e) => handleCustomOutboundSecretChange(e.target.value)}
                      placeholder="Paste your secret here (minimum 32 characters)"
                      rows={3}
                      status={customOutboundSecret.length > 0 && customOutboundSecret.length < 32 ? 'error' : ''}
                    />
                    {customOutboundSecret.length > 0 && customOutboundSecret.length < 32 && (
                      <Text type="danger" style={{ fontSize: '12px' }}>
                        Secret must be at least 32 characters ({customOutboundSecret.length}/32)
                      </Text>
                    )}
                  </Space>
                )}
              </>
            )}
          </Space>
        </Card>
      )}

      {/* Inbound Callback Authentication (Separate Credentials Mode Only) */}
      {showInbound && authMode === 'separate_credentials' && (
        <Card>
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div>
              <Title level={5}>
                <SafetyOutlined /> Inbound Callback Authentication
              </Title>
              <Text type="secondary">
                Secret for validating incoming callback requests
              </Text>
            </div>

            <Radio.Group
              value={callbackSecretMode}
              onChange={(e) => handleCallbackSecretModeChange(e.target.value)}
            >
              <Space direction="vertical">
                <div style={{ display: 'flex', alignItems: 'center' }}>
                  <Radio value="provide" style={{ marginTop: '4px' }} />
                  <Text style={{ marginLeft: '8px' }}>Provide your secret</Text>
                </div>
                <div style={{ display: 'flex', alignItems: 'center' }}>
                  <Radio value="generate" style={{ marginTop: '4px' }} />
                  <Text style={{ marginLeft: '8px' }}>Generate new secret</Text>
                </div>
              </Space>
            </Radio.Group>

            {callbackSecretMode === 'generate' ? (
              <Space direction="vertical" size="small" style={{ width: '100%' }}>
                {isCallbackRedacted ? (
                  <Alert
                    message="Secret Configured"
                    description="A secret is configured but hidden for security. Click regenerate to create a new one."
                    type="info"
                    showIcon
                  />
                ) : (
                  <Alert
                    message="Callback Secret Generated"
                    description="Use this secret to sign callback requests sent to Lassare"
                    type="success"
                    showIcon
                  />
                )}
                <Input.Password
                  value={generatedCallbackSecret}
                  readOnly
                  disabled={isCallbackRedacted}
                />
                <Space style={{ marginTop: 8 }}>
                  {!isCallbackRedacted && (
                    <Button
                      type="primary"
                      icon={<CopyOutlined />}
                      onClick={() => handleCopySecret(generatedCallbackSecret, 'Callback secret', 'callback')}
                    >
                      Copy Secret
                    </Button>
                  )}
                  <Button
                    icon={<ReloadOutlined />}
                    onClick={handleRegenerateCallback}
                  >
                    Regenerate
                  </Button>
                </Space>
              </Space>
            ) : (
              <Space direction="vertical" size="small" style={{ width: '100%' }}>
                <Alert
                  message="Minimum 32 characters required"
                  type="info"
                  showIcon
                />
                <TextArea
                  value={customCallbackSecret}
                  onChange={(e) => handleCustomCallbackSecretChange(e.target.value)}
                  placeholder="Paste your callback secret here (minimum 32 characters)"
                  rows={3}
                  status={customCallbackSecret.length > 0 && customCallbackSecret.length < 32 ? 'error' : ''}
                />
                {customCallbackSecret.length > 0 && customCallbackSecret.length < 32 && (
                  <Text type="danger" style={{ fontSize: '12px' }}>
                    Secret must be at least 32 characters ({customCallbackSecret.length}/32)
                  </Text>
                )}
              </Space>
            )}
          </Space>
        </Card>
      )}
    </Space>
  );
}
