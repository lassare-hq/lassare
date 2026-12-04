/**
 * Configuration Form Component
 *
 * Form for editing project configuration with inheritance indicators.
 *
 * Features:
 * - Dynamic form fields based on configuration schema
 * - "Inherited from Environment" badges for inherited values
 * - Validation and error handling
 */

'use client';

import React, { useState } from 'react';
import { Form, Input, InputNumber, Button, Space, Tag, message } from 'antd';
import { SaveOutlined, InfoCircleOutlined } from '@ant-design/icons';

interface ConfigurationFormProps {
  config: Record<string, any>;
  onSave: (config: Record<string, any>) => Promise<void>;
  inheritedConfig?: Record<string, any>;
}

export default function ConfigurationForm({
  config,
  onSave,
  inheritedConfig = {},
}: ConfigurationFormProps): React.JSX.Element {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);

  React.useEffect(() => {
    form.setFieldsValue(config);
  }, [config, form]);

  const handleSubmit = async (values: Record<string, any>) => {
    setSaving(true);
    try {
      await onSave(values);
    } catch (error) {
      message.error('Failed to save configuration');
      console.error(error);
    } finally {
      setSaving(false);
    }
  };

  const isInherited = (key: string): boolean => {
    return config[key] === undefined && inheritedConfig[key] !== undefined;
  };

  return (
    <Form form={form} layout="vertical" onFinish={handleSubmit}>
      <Form.Item
        label={
          <Space>
            <span>Slack Workspace ID</span>
            {isInherited('slackWorkspaceId') && (
              <Tag color="blue" style={{ fontSize: '10px' }}>
                Inherited from Environment
              </Tag>
            )}
          </Space>
        }
        name="slackWorkspaceId"
        rules={[{ pattern: /^T[A-Z0-9]{8,}$/, message: 'Invalid Slack Workspace ID format' }]}
        tooltip={{
          title: 'Slack workspace ID (e.g., T123ABC456). Leave empty to inherit from environment.',
          icon: <InfoCircleOutlined />,
        }}
      >
        <Input placeholder="T123ABC456" />
      </Form.Item>

      <Form.Item
        label={
          <Space>
            <span>Default Channel</span>
            {isInherited('defaultChannel') && (
              <Tag color="blue" style={{ fontSize: '10px' }}>
                Inherited from Environment
              </Tag>
            )}
          </Space>
        }
        name="defaultChannel"
        rules={[
          {
            pattern: /^#[a-z0-9-_]+$/,
            message:
              'Channel must start with # and contain only lowercase letters, numbers, hyphens, and underscores',
          },
        ]}
        tooltip={{
          title:
            'Default Slack channel for approval requests (e.g., #approvals). Leave empty to inherit.',
          icon: <InfoCircleOutlined />,
        }}
      >
        <Input placeholder="#approvals" />
      </Form.Item>

      <Form.Item
        label={
          <Space>
            <span>Webhook URL</span>
            {isInherited('webhookUrl') && (
              <Tag color="blue" style={{ fontSize: '10px' }}>
                Inherited from Environment
              </Tag>
            )}
          </Space>
        }
        name="webhookUrl"
        rules={[{ type: 'url', message: 'Please enter a valid URL' }]}
        tooltip={{
          title: 'URL to receive decision webhooks. Leave empty to inherit from environment.',
          icon: <InfoCircleOutlined />,
        }}
      >
        <Input placeholder="https://api.example.com/webhooks/decisions" />
      </Form.Item>

      <Form.Item
        label={
          <Space>
            <span>Timeout (seconds)</span>
            {isInherited('timeoutSeconds') && (
              <Tag color="blue" style={{ fontSize: '10px' }}>
                Inherited from Environment
              </Tag>
            )}
          </Space>
        }
        name="timeoutSeconds"
        rules={[
          {
            type: 'number',
            min: 60,
            max: 86400,
            message: 'Timeout must be between 60 and 86400 seconds',
          },
        ]}
        tooltip={{
          title:
            'Request timeout in seconds (60 to 86400). Leave empty to inherit from environment.',
          icon: <InfoCircleOutlined />,
        }}
      >
        <InputNumber min={60} max={86400} style={{ width: '100%' }} placeholder="3600" />
      </Form.Item>

      <div
        style={{
          padding: '12px',
          backgroundColor: '#f0f5ff',
          borderRadius: '4px',
          marginBottom: '16px',
        }}
      >
        <Space direction="vertical" size={4}>
          <span style={{ fontSize: '12px', fontWeight: 500 }}>Configuration Inheritance</span>
          <span style={{ fontSize: '12px', color: '#666' }}>
            Leave fields empty to inherit values from the environment or company level. Override
            values here to apply project-specific configuration.
          </span>
        </Space>
      </div>

      <Form.Item>
        <Space>
          <Button type="primary" htmlType="submit" icon={<SaveOutlined />} loading={saving}>
            Save Configuration
          </Button>
          <Button onClick={() => form.resetFields()}>Reset</Button>
        </Space>
      </Form.Item>
    </Form>
  );
}
