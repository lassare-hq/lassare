/**
 * DNS Instructions Component
 *
 * Email Connector
 *
 * Displays DNS record setup instructions for custom email domain verification.
 * Includes SPF and DKIM records with copy-to-clipboard functionality.
 */

'use client';

import React from 'react';
import { Space, Typography, Card, Table, Button, Tooltip, Alert, App, Steps, Divider } from 'antd';
import {
  CopyOutlined,
  CheckCircleOutlined,
  ExclamationCircleOutlined,
  SafetyOutlined,
  ClockCircleOutlined,
} from '@ant-design/icons';

const { Title, Text, Paragraph } = Typography;

interface DNSRecord {
  type: string;
  host: string;
  value: string;
  description?: string;
}

interface DNSInstructionsData {
  domain: string;
  spf_record: DNSRecord;
  dkim_records: DNSRecord[];
  verification_status: string;
  instructions: string;
}

interface Props {
  data: DNSInstructionsData;
}

export default function DNSInstructions({ data }: Props): React.JSX.Element {
  const { message } = App.useApp();

  const copyToClipboard = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(`${label} copied to clipboard`);
    } catch {
      message.error('Failed to copy to clipboard');
    }
  };

  const RecordRow = ({ record, label }: { record: DNSRecord; label: string }) => (
    <Card size="small" style={{ marginBottom: 12, background: '#fafafa' }}>
      <Space direction="vertical" size="small" style={{ width: '100%' }}>
        <Space>
          <Text strong>{record.type} Record</Text>
          {record.description && (
            <Text type="secondary" style={{ fontSize: '12px' }}>
              ({record.description})
            </Text>
          )}
        </Space>

        <div>
          <Text type="secondary" style={{ fontSize: '12px' }}>Host / Name:</Text>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Text code style={{ flex: 1, wordBreak: 'break-all' }}>{record.host}</Text>
            <Tooltip title="Copy host">
              <Button
                type="text"
                size="small"
                icon={<CopyOutlined />}
                onClick={() => copyToClipboard(record.host, 'Host')}
              />
            </Tooltip>
          </div>
        </div>

        <div>
          <Text type="secondary" style={{ fontSize: '12px' }}>Value:</Text>
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
            <Text
              code
              style={{
                flex: 1,
                wordBreak: 'break-all',
                whiteSpace: 'pre-wrap',
                fontSize: '11px',
              }}
            >
              {record.value}
            </Text>
            <Tooltip title="Copy value">
              <Button
                type="text"
                size="small"
                icon={<CopyOutlined />}
                onClick={() => copyToClipboard(record.value, 'Value')}
              />
            </Tooltip>
          </div>
        </div>
      </Space>
    </Card>
  );

  const statusIcon = {
    pending: <ExclamationCircleOutlined style={{ color: '#faad14' }} />,
    verifying: <ClockCircleOutlined style={{ color: '#1890ff' }} />,
    verified: <CheckCircleOutlined style={{ color: '#52c41a' }} />,
    failed: <ExclamationCircleOutlined style={{ color: '#ff4d4f' }} />,
  };

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      {/* Status Banner */}
      <Alert
        message={
          <Space>
            {statusIcon[data.verification_status as keyof typeof statusIcon] || statusIcon.pending}
            <Text strong>
              Status: {data.verification_status.charAt(0).toUpperCase() + data.verification_status.slice(1)}
            </Text>
          </Space>
        }
        description={
          data.verification_status === 'verified'
            ? 'Your domain is verified and ready to send emails.'
            : 'Add the DNS records below to verify your domain.'
        }
        type={data.verification_status === 'verified' ? 'success' : 'info'}
        showIcon={false}
      />

      {/* Setup Steps */}
      <Steps
        direction="vertical"
        size="small"
        current={data.verification_status === 'verified' ? 3 : 1}
        items={[
          {
            title: 'Add SPF Record',
            description: 'Authorizes Amazon SES to send emails on behalf of your domain',
            status: data.verification_status === 'verified' ? 'finish' : 'process',
          },
          {
            title: 'Add DKIM Records',
            description: 'Enables email signing for better deliverability',
            status: data.verification_status === 'verified' ? 'finish' : 'wait',
          },
          {
            title: 'Verify Domain',
            description: 'Click Verify DNS to confirm your records are set up correctly',
            status: data.verification_status === 'verified' ? 'finish' : 'wait',
          },
        ]}
      />

      <Divider />

      {/* SPF Record */}
      <div>
        <Title level={5}>
          <SafetyOutlined style={{ marginRight: 8 }} />
          1. SPF Record
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 8 }}>
          Add this TXT record to your domain's DNS to authorize email sending.
        </Paragraph>
        <RecordRow record={data.spf_record} label="SPF" />
      </div>

      {/* DKIM Records */}
      <div>
        <Title level={5}>
          <SafetyOutlined style={{ marginRight: 8 }} />
          2. DKIM Records
        </Title>
        <Paragraph type="secondary" style={{ marginBottom: 8 }}>
          Add these CNAME records to enable DKIM email signing.
        </Paragraph>
        {data.dkim_records.length > 0 ? (
          data.dkim_records.map((record, index) => (
            <RecordRow key={index} record={record} label={`DKIM ${index + 1}`} />
          ))
        ) : (
          <Alert
            message="DKIM records will be provided after initial verification"
            description="Check the AWS SES console or refresh after a few minutes."
            type="info"
            showIcon
          />
        )}
      </div>

      {/* Help Text */}
      <Alert
        message="DNS Propagation"
        description={
          <Space direction="vertical" size="small">
            <Text>
              DNS changes can take up to 72 hours to propagate worldwide.
              Most changes complete within 15-30 minutes.
            </Text>
            <Text type="secondary">
              If verification fails, wait a few minutes and try again.
            </Text>
          </Space>
        }
        type="warning"
        showIcon
        icon={<ClockCircleOutlined />}
      />
    </Space>
  );
}
