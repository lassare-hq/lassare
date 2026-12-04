/**
 * Test Result Modal Component
 *
 * Displays detailed test results with success/error information.
 *
 * Features:
 * - 4-part error structure (problem, root cause, steps, docs)
 * - Success details (test ID, response time, etc.)
 * - Copy test ID button
 * - Links to documentation
 */

'use client';

import React from 'react';
import { Modal, Alert, Typography, Space, Button, Divider, Tag, Card, message } from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  CopyOutlined,
  LinkOutlined,
} from '@ant-design/icons';

const { Text, Paragraph } = Typography;

interface TestResultModalProps {
  open: boolean;
  onClose: () => void;
  result: any;
  testType: 'slack' | 'email' | 'webhook';
}

export default function TestResultModal({
  open,
  onClose,
  result,
  testType,
}: TestResultModalProps): React.JSX.Element {
  if (!result) return <></>;

  const handleCopyTestId = () => {
    navigator.clipboard.writeText(result.testId || result.test_id);
    message.success('Test ID copied to clipboard');
  };

  const getTestTypeLabel = () => {
    switch (testType) {
      case 'slack':
        return 'Slack';
      case 'email':
        return 'Email';
      case 'webhook':
        return 'Webhook';
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={[
        <Button key="close" type="primary" onClick={onClose}>
          Close
        </Button>,
      ]}
      width={600}
      title={
        <Space>
          {result.success ? (
            <CheckCircleOutlined style={{ color: '#52c41a', fontSize: '20px' }} />
          ) : (
            <CloseCircleOutlined style={{ color: '#ff4d4f', fontSize: '20px' }} />
          )}
          <span>
            {getTestTypeLabel()} Integration Test {result.success ? 'Successful' : 'Failed'}
          </span>
        </Space>
      }
    >
      <Space direction="vertical" style={{ width: '100%' }} size="large">
        {/* Result Summary */}
        <Alert message={result.message} type={result.success ? 'success' : 'error'} showIcon />

        {/* Test ID */}
        <Card size="small" style={{ background: '#fafafa' }}>
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <div>
              <Text type="secondary" style={{ fontSize: '12px' }}>
                Test ID
              </Text>
              <div>
                <Text code style={{ fontSize: '14px' }}>
                  {result.testId || result.test_id}
                </Text>
              </div>
            </div>
            <Button size="small" icon={<CopyOutlined />} onClick={handleCopyTestId}>
              Copy
            </Button>
          </Space>
        </Card>

        {/* Success Details */}
        {result.success && result.details && (
          <div>
            <Text strong>Details</Text>
            <Card size="small" style={{ marginTop: '8px' }}>
              <Space direction="vertical" size="small" style={{ width: '100%' }}>
                {Object.entries(result.details).map(([key, value]) => (
                  <div key={key}>
                    <Text type="secondary" style={{ fontSize: '12px' }}>
                      {key.replace(/([A-Z])/g, ' $1').replace(/^./, str => str.toUpperCase())}:
                    </Text>
                    <br />
                    <Text code>{String(value)}</Text>
                  </div>
                ))}
              </Space>
            </Card>
          </div>
        )}

        {/* Error Details (4-part structure) */}
        {!result.success && result.details && (
          <>
            <Divider style={{ margin: '8px 0' }} />

            {/* Problem */}
            {result.details.problem && (
              <div>
                <Text strong style={{ color: '#ff4d4f' }}>
                  Problem
                </Text>
                <Paragraph style={{ marginTop: '4px', marginBottom: '12px' }}>
                  {result.details.problem}
                </Paragraph>
              </div>
            )}

            {/* Root Cause */}
            {result.details.root_cause && (
              <div>
                <Text strong>Root Cause</Text>
                <Paragraph style={{ marginTop: '4px', marginBottom: '12px' }}>
                  {result.details.root_cause}
                </Paragraph>
              </div>
            )}

            {/* Resolution Steps */}
            {result.details.resolution_steps && result.details.resolution_steps.length > 0 && (
              <div>
                <Text strong>How to Fix</Text>
                <ol style={{ marginTop: '8px', paddingLeft: '20px' }}>
                  {result.details.resolution_steps.map((step: string, index: number) => (
                    <li key={index}>
                      <Text>{step}</Text>
                    </li>
                  ))}
                </ol>
              </div>
            )}

            {/* Documentation Link */}
            {result.details.documentation_url && (
              <div style={{ marginTop: '16px' }}>
                <Button
                  type="link"
                  icon={<LinkOutlined />}
                  href={result.details.documentation_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ padding: 0 }}
                >
                  View troubleshooting documentation →
                </Button>
              </div>
            )}
          </>
        )}

        {/* Error Code Tag */}
        {!result.success && result.error && (
          <div>
            <Text type="secondary" style={{ fontSize: '12px' }}>
              Error Code
            </Text>
            <br />
            <Tag color="error" style={{ marginTop: '4px' }}>
              {result.error}
            </Tag>
          </div>
        )}
      </Space>
    </Modal>
  );
}
