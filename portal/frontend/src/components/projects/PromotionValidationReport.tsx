/**
 * Promotion Validation Report Component
 *
 * Displays ALL validation errors from configuration promotion attempt
 * with remediation steps atomic promotion requirements.
 *
 * Features:
 * - ALL-OR-NOTHING validation display (all errors must be fixed)
 * - Remediation steps for each error type
 * - Clear error categorization
 * - Documentation links
 */

'use client';

import React from 'react';
import { Alert, List, Typography, Space, Tag, Divider, Button } from 'antd';
import {
  ExclamationCircleOutlined,
  CloseCircleOutlined,
  InfoCircleOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { useTimezone } from '@/hooks/useTimezone';

const { Text, Title, Paragraph } = Typography;

export interface ValidationError {
  code: string;
  field?: string;
  message: string;
  remediationSteps: string[];
  documentationUrl?: string;
  severity: 'error' | 'warning';
}

export interface PromotionValidationResult {
  success: boolean;
  errors: ValidationError[];
  timestamp: string;
  sourceProjectId: string;
  targetProjectId: string;
}

interface PromotionValidationReportProps {
  validationResult: PromotionValidationResult;
  onRetry?: () => void;
  onClose?: () => void;
}

const errorCategories: Record<string, string> = {
  webhook_unreachable: 'Webhook Connectivity',
  invalid_slack_token: 'Slack Integration',
  invalid_email_domain: 'Email Configuration',
  invalid_json_syntax: 'Configuration Syntax',
  circular_dependency: 'Dependency Issue',
  missing_required_field: 'Missing Configuration',
  invalid_url_format: 'URL Validation',
  timeout_out_of_range: 'Configuration Values',
};

export default function PromotionValidationReport({
  validationResult,
  onRetry,
  onClose,
}: PromotionValidationReportProps): React.JSX.Element {
  const { formatDateTime } = useTimezone();
  const { success, errors, timestamp } = validationResult;

  if (success) {
    return (
      <Alert
        message="Validation Successful"
        description="All configuration checks passed. Configuration promotion completed successfully."
        type="success"
        showIcon
        icon={<InfoCircleOutlined />}
        closable={Boolean(onClose)}
        onClose={onClose}
      />
    );
  }

  const errorCount = errors.filter(e => e.severity === 'error').length;
  const warningCount = errors.filter(e => e.severity === 'warning').length;

  return (
    <div style={{ maxWidth: '100%' }}>
      {/* Summary Alert */}
      <Alert
        message={`Configuration Promotion Failed (${errorCount} ${errorCount === 1 ? 'Error' : 'Errors'})`}
        description={
          <Space direction="vertical" size={4}>
            <Text>
              The configuration promotion was rejected because of validation failures. All errors
              must be fixed before promotion can succeed.
            </Text>
            <Text type="secondary">
              Validation performed at {formatDateTime(timestamp)}
            </Text>
          </Space>
        }
        type="error"
        showIcon
        icon={<ExclamationCircleOutlined />}
      />

      <Divider />

      {/* Error Details */}
      <Space direction="vertical" size="middle" style={{ width: '100%' }}>
        <div>
          <Title level={4} style={{ marginBottom: '8px' }}>
            Validation Errors
          </Title>
          <Space>
            <Tag color="error">
              {errorCount} Error{errorCount !== 1 ? 's' : ''}
            </Tag>
            {warningCount > 0 && (
              <Tag color="warning">
                {warningCount} Warning{warningCount !== 1 ? 's' : ''}
              </Tag>
            )}
          </Space>
        </div>

        <List
          dataSource={errors}
          renderItem={(error, index) => (
            <List.Item
              key={index}
              style={{
                borderLeft: `4px solid ${error.severity === 'error' ? '#ff4d4f' : '#faad14'}`,
                paddingLeft: '16px',
                backgroundColor: error.severity === 'error' ? '#fff1f0' : '#fffbe6',
                marginBottom: '16px',
                borderRadius: '4px',
              }}
            >
              <Space direction="vertical" size="small" style={{ width: '100%' }}>
                {/* Error Header */}
                <div
                  style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}
                >
                  <Space>
                    <CloseCircleOutlined
                      style={{ color: error.severity === 'error' ? '#ff4d4f' : '#faad14' }}
                    />
                    <Text strong>
                      {errorCategories[error.code] || 'Configuration Error'}
                      {error.field && ` (${error.field})`}
                    </Text>
                  </Space>
                  <Tag color={error.severity === 'error' ? 'error' : 'warning'}>{error.code}</Tag>
                </div>

                {/* Error Message */}
                <Paragraph style={{ marginBottom: '8px', marginTop: '4px' }}>
                  {error.message}
                </Paragraph>

                {/* Remediation Steps */}
                {error.remediationSteps.length > 0 && (
                  <div>
                    <Text strong style={{ fontSize: '12px', color: '#666' }}>
                      How to fix:
                    </Text>
                    <List
                      size="small"
                      dataSource={error.remediationSteps}
                      renderItem={(step, stepIndex) => (
                        <List.Item style={{ padding: '4px 0', border: 'none' }}>
                          <Text style={{ fontSize: '12px' }}>
                            {stepIndex + 1}. {step}
                          </Text>
                        </List.Item>
                      )}
                    />
                  </div>
                )}

                {/* Documentation Link */}
                {error.documentationUrl && (
                  <div>
                    <a
                      href={error.documentationUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ fontSize: '12px' }}
                    >
                      Learn more in documentation →
                    </a>
                  </div>
                )}
              </Space>
            </List.Item>
          )}
        />

        {/* All-or-Nothing Notice */}
        <Alert
          message="All-or-Nothing Validation"
          description={
            <Space direction="vertical" size={4}>
              <Text>
                Configuration promotion requires ALL validation checks to pass. Fix all errors
                listed above, then retry the promotion.
              </Text>
              <Text type="secondary" style={{ fontSize: '12px' }}>
                A snapshot of the target configuration has been saved and can be restored if needed
                (24-hour retention).
              </Text>
            </Space>
          }
          type="info"
          showIcon
          style={{ marginTop: '16px' }}
        />

        {/* Action Buttons */}
        <div style={{ marginTop: '16px' }}>
          <Space>
            {onRetry && (
              <Button type="primary" icon={<ReloadOutlined />} onClick={onRetry}>
                Retry Promotion
              </Button>
            )}
            {onClose && <Button onClick={onClose}>Close</Button>}
          </Space>
        </div>
      </Space>
    </div>
  );
}
