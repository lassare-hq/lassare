/**
 * Circuit Breaker Badge Component
 *
 * Displays circuit breaker status with color-coded badge.
 *
 * Features:
 * - Visual status indicator (open/closed/disabled)
 * - Failure count display
 * - Tooltip with additional context
 */

'use client';

import React from 'react';
import { Badge, Space, Tag, Tooltip, Typography } from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  WarningOutlined,
  StopOutlined,
} from '@ant-design/icons';

const { Text } = Typography;

interface Webhook {
  enabled: boolean;
  circuitBreakerOpen: boolean;
  failureCount: number;
}

interface CircuitBreakerBadgeProps {
  webhook: Webhook;
  showFailureCount?: boolean;
}

export default function CircuitBreakerBadge({
  webhook,
  showFailureCount = true,
}: CircuitBreakerBadgeProps): React.JSX.Element {
  if (!webhook.enabled) {
    return (
      <Tooltip title="Webhook is disabled and will not receive events">
        <Badge
          status="default"
          text={
            <Space size={4}>
              <StopOutlined />
              <Text type="secondary">Disabled</Text>
            </Space>
          }
        />
      </Tooltip>
    );
  }

  if (webhook.circuitBreakerOpen) {
    return (
      <Tooltip
        title={
          <Space direction="vertical" size={4}>
            <Text>Circuit breaker is open due to repeated failures</Text>
            <Text>New events will not be delivered until manually reset</Text>
            <Text>Failed events are stored in the Dead Letter Queue</Text>
          </Space>
        }
      >
        <Space size={8}>
          <Badge
            status="error"
            text={
              <Space size={4}>
                <WarningOutlined />
                <Text type="danger" strong>
                  Circuit Breaker Open
                </Text>
              </Space>
            }
          />
          {showFailureCount && (
            <Tag color="red" icon={<CloseCircleOutlined />}>
              {webhook.failureCount} consecutive failures
            </Tag>
          )}
        </Space>
      </Tooltip>
    );
  }

  return (
    <Tooltip title="Webhook is active and delivering events">
      <Space size={8}>
        <Badge
          status="success"
          text={
            <Space size={4}>
              <CheckCircleOutlined />
              <Text type="success" strong>
                Active
              </Text>
            </Space>
          }
        />
        {showFailureCount && webhook.failureCount > 0 && (
          <Tag color="warning">
            {webhook.failureCount} recent failure{webhook.failureCount > 1 ? 's' : ''}
          </Tag>
        )}
      </Space>
    </Tooltip>
  );
}
