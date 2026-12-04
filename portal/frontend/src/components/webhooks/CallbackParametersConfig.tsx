/**
 * Callback Parameters Configuration Component
 *
 * UI for configuring which parameters to include in callback requests.
 *
 * Features:
 * - Display required fields (request_id, decision) - not editable
 * - Checkboxes for optional fields: decided_by, reason, metadata
 * - Note: "reason is required for rejections" - shown as info
 * - Example callback payload preview
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Card,
  Space,
  Typography,
  Alert,
  Checkbox,
  Divider,
  Tag,
  Row,
  Col,
} from 'antd';
import {
  CheckCircleOutlined,
  InfoCircleOutlined,
  ApiOutlined,
  LockOutlined,
} from '@ant-design/icons';

const { Text, Title } = Typography;

interface CallbackParametersConfigProps {
  selectedOptionalFields?: string[];
  onChange?: (fields: string[]) => void;
}

// Required fields (always included)
const REQUIRED_FIELDS = [
  { name: 'request_id', description: 'Unique identifier of the approval request', example: 'req_abc123' },
  { name: 'decision', description: 'Approval decision (approved/rejected)', example: 'approved' },
  { name: 'reason', description: 'Reason for the decision (required for rejections, optional for approvals)', example: 'Security review complete', tag: 'Required for rejections' },
];

// Optional fields (user can choose)
const OPTIONAL_FIELDS = [
  { name: 'decided_by', description: 'Email of the person who made the decision', example: 'approver@example.com' },
  { name: 'metadata', description: 'Additional context - stored in approval logs for audit trail', example: '{"ticket": "JIRA-123", "reviewed_by": "alice"}' },
];

export default function CallbackParametersConfig({
  selectedOptionalFields = [],
  onChange,
}: CallbackParametersConfigProps): React.JSX.Element {
  const [selected, setSelected] = useState<string[]>(selectedOptionalFields);

  useEffect(() => {
    setSelected(selectedOptionalFields);
  }, [selectedOptionalFields]);

  const handleFieldToggle = (fieldName: string, checked: boolean) => {
    const newSelected = checked
      ? [...selected, fieldName]
      : selected.filter((f) => f !== fieldName);
    setSelected(newSelected);
    if (onChange) {
      onChange(newSelected);
    }
  };

  // Generate example payload
  const generateExamplePayload = () => {
    const payload: any = {
      request_id: 'req_abc123',
      decision: 'approved',
      reason: 'All security checks passed', // Always included (required for rejections, optional for approvals)
    };

    if (selected.includes('decided_by')) {
      payload.decided_by = 'approver@example.com';
    }
    if (selected.includes('metadata')) {
      payload.metadata = {
        ticket: 'JIRA-123',
        reviewed_at: '2024-01-15T10:30:00Z',
      };
    }

    return JSON.stringify(payload, null, 2);
  };

  return (
    <Space direction="vertical" size="large" style={{ width: '100%' }}>
      <Card>
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Title level={5}>
              <ApiOutlined /> Callback Parameters
            </Title>
            <Text type="secondary">
              Configure which fields to include when sending approval decisions back to Lassare
            </Text>
          </div>

          <Alert
            message="About Callback Parameters"
            description="When your system makes an approval decision, it sends a callback request to Lassare with the decision details. Configure which fields to include in this callback."
            type="info"
            showIcon
            icon={<InfoCircleOutlined />}
          />

          {/* Required Fields */}
          <div>
            <Title level={5} style={{ fontSize: '14px', marginBottom: '12px' }}>
              <LockOutlined /> Required Fields
            </Title>
            <Text type="secondary" style={{ fontSize: '12px', display: 'block', marginBottom: '12px' }}>
              These fields are always included in callback requests
            </Text>

            <Space direction="vertical" size="small" style={{ width: '100%' }}>
              {REQUIRED_FIELDS.map((field) => (
                <Card key={field.name} size="small" style={{ background: '#f5f5f5' }}>
                  <Row gutter={16}>
                    <Col span={6}>
                      <Space>
                        <CheckCircleOutlined style={{ color: '#52c41a' }} />
                        <Text code strong>
                          {field.name}
                        </Text>
                        <Tag color={(field as any).tag ? 'orange' : 'red'}>
                          {(field as any).tag || 'Required'}
                        </Tag>
                      </Space>
                    </Col>
                    <Col span={18}>
                      <Space direction="vertical" size={0}>
                        <Text type="secondary">{field.description}</Text>
                        <Text type="secondary" style={{ fontSize: '12px' }}>
                          Example: <Text code>{field.example}</Text>
                        </Text>
                      </Space>
                    </Col>
                  </Row>
                </Card>
              ))}
            </Space>
          </div>

          <Divider />

          {/* Optional Fields */}
          <div>
            <Title level={5} style={{ fontSize: '14px', marginBottom: '12px' }}>
              Optional Fields
            </Title>
            <Text type="secondary" style={{ fontSize: '12px', display: 'block', marginBottom: '12px' }}>
              Select which additional fields to include in callback requests
            </Text>

            <Space direction="vertical" size="small" style={{ width: '100%' }}>
              {OPTIONAL_FIELDS.map((field) => (
                <Card key={field.name} size="small">
                  <Row gutter={16} align="middle">
                    <Col span={6}>
                      <Checkbox
                        checked={selected.includes(field.name)}
                        onChange={(e) => handleFieldToggle(field.name, e.target.checked)}
                      >
                        <Text code strong>
                          {field.name}
                        </Text>
                      </Checkbox>
                      {field.name === 'reason' && (
                        <Tag color="orange" style={{ marginLeft: 8 }}>
                          Required for rejections
                        </Tag>
                      )}
                    </Col>
                    <Col span={18}>
                      <Space direction="vertical" size={0}>
                        <Text type="secondary">{field.description}</Text>
                        <Text type="secondary" style={{ fontSize: '12px' }}>
                          Example: <Text code>{field.example}</Text>
                        </Text>
                      </Space>
                    </Col>
                  </Row>
                </Card>
              ))}
            </Space>
          </div>

          <Divider />

          {/* Example Callback Payload */}
          <div>
            <Title level={5} style={{ fontSize: '14px', marginBottom: '12px' }}>
              Example Callback Payload
            </Title>
            <Text type="secondary" style={{ fontSize: '12px', display: 'block', marginBottom: '12px' }}>
              This is what your callback request will look like with the current configuration
            </Text>

            <pre
              style={{
                background: '#f5f5f5',
                padding: '16px',
                borderRadius: '4px',
                fontFamily: 'monospace',
                fontSize: '13px',
                overflow: 'auto',
                maxHeight: '300px',
              }}
            >
              {generateExamplePayload()}
            </pre>

            <Alert
              message="Callback Endpoint"
              description={
                <Space direction="vertical" size={0}>
                  <Text>Your callback requests should be sent to:</Text>
                  {typeof window !== 'undefined' && window.location.hostname.includes('dev') ? (
                    <>
                      <Text code style={{ display: 'block', marginTop: 4 }}>
                        POST https://api-dev.lassare.com/v1/approvals/callback
                      </Text>
                      <Text type="secondary" style={{ fontSize: '12px', marginTop: 4 }}>
                        Dev environment - Production uses: https://api.lassare.com/v1/approvals/callback
                      </Text>
                    </>
                  ) : (
                    <>
                      <Text code style={{ display: 'block', marginTop: 4 }}>
                        POST https://api.lassare.com/v1/approvals/callback
                      </Text>
                      <Text type="secondary" style={{ fontSize: '12px', marginTop: 4 }}>
                        The exact callback URL will be provided after webhook creation
                      </Text>
                    </>
                  )}
                </Space>
              }
              type="info"
              showIcon
              style={{ marginTop: 12 }}
            />
          </div>
        </Space>
      </Card>
    </Space>
  );
}
