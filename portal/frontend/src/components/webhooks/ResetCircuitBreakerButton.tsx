/**
 * Reset Circuit Breaker Button Component
 *
 * Button with confirmation dialog to reset circuit breaker.
 *
 * Features:
 * - Confirmation dialog with warning
 * - Loading state during reset
 * - Success/error feedback
 */

'use client';

import React, { useState } from 'react';
import { Button, App, Typography, Space } from 'antd';
import { ReloadOutlined, WarningOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import api from '@/services/api-client';

const { Text, Paragraph } = Typography;

interface ResetCircuitBreakerButtonProps {
  webhookId: string;
  onSuccess?: () => void;
  disabled?: boolean;
}

export default function ResetCircuitBreakerButton({
  webhookId,
  onSuccess,
  disabled = false,
}: ResetCircuitBreakerButtonProps): React.JSX.Element {
  const { message, modal } = App.useApp();
  const [loading, setLoading] = useState(false);

  const handleReset = () => {
    modal.confirm({
      title: 'Reset Circuit Breaker?',
      icon: <ExclamationCircleOutlined />,
      content: (
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <Paragraph>
            This will reset the circuit breaker and allow webhook deliveries to resume.
          </Paragraph>
          <div
            style={{
              padding: '12px',
              background: '#fff7e6',
              borderRadius: '4px',
              border: '1px solid #ffd591',
            }}
          >
            <Space>
              <WarningOutlined style={{ color: '#fa8c16' }} />
              <Text strong style={{ color: '#fa8c16' }}>
                Important:
              </Text>
            </Space>
            <Paragraph style={{ marginTop: '8px', marginBottom: 0 }}>
              Make sure your endpoint is fixed and ready to receive events. If the endpoint is still
              failing, the circuit breaker will open again after 3 failures.
            </Paragraph>
          </div>
        </Space>
      ),
      okText: 'Reset Circuit Breaker',
      okType: 'primary',
      cancelText: 'Cancel',
      onOk: async () => {
        setLoading(true);
        try {
          await api.post(`/webhooks/${webhookId}/reset-circuit-breaker`);
          message.success('Circuit breaker reset successfully');
          onSuccess?.();
        } catch (error: any) {
          if (error.response?.status === 404) {
            message.error('Webhook not found or circuit breaker endpoint not available');
          } else if (error.response?.status === 403) {
            message.error('You do not have permission to reset this circuit breaker');
          } else {
            message.error(error.response?.data?.detail || 'Failed to reset circuit breaker');
          }
          console.error(error);
        } finally {
          setLoading(false);
        }
      },
    });
  };

  return (
    <Button
      type="primary"
      danger
      icon={<ReloadOutlined />}
      loading={loading}
      disabled={disabled}
      onClick={handleReset}
    >
      Reset Circuit Breaker
    </Button>
  );
}
