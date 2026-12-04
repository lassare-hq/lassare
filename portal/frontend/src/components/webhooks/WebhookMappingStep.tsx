'use client';

/**
 * WebhookMappingStep Component
 * Updated: Phase 48 - Wizard hardening
 *
 * Step in the promotion wizard for mapping staging webhooks to production webhooks.
 *
 * Phase 48 restrictions:
 * - "Create new" option REMOVED - webhooks must be created in Settings → Webhooks first
 * - "Make global" option REMOVED - webhook URLs are typically environment-specific
 * - Only "Use existing" is available to map to verified production webhooks
 */

import { useState, useEffect } from 'react';
import {
  Card,
  Table,
  Select,
  Radio,
  Space,
  Tag,
  Typography,
  Alert,
  Tooltip,
  Empty,
} from 'antd';
import {
  ApiOutlined,
  ArrowRightOutlined,
  PlusOutlined,
  LinkOutlined,
  GlobalOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text } = Typography;

export interface WebhookMappingItem {
  stagingWebhookId: string;
  stagingWebhookName: string;
  stagingEnvironment: string | null;
  // Mapping selection
  action: 'use_existing' | 'create_new' | 'make_global';
  productionWebhookId?: string | null;
  productionWebhookName?: string | null;
}

interface ProductionWebhook {
  webhookId: string;
  displayName: string;
  url: string;
  environmentId?: string | null;
}

interface WebhookMappingStepProps {
  /** Staging webhooks that need mapping */
  stagingWebhooks: WebhookMappingItem[];
  /** Available production webhooks to map to */
  productionWebhooks: ProductionWebhook[];
  /** Global webhooks (available in all environments) */
  globalWebhooks: ProductionWebhook[];
  /** Current mapping selections */
  mappings: Record<string, { action: string; targetId?: string }>;
  /** Callback when mappings change */
  onMappingsChange: (mappings: Record<string, { action: string; targetId?: string }>) => void;
  /** Whether all required mappings are complete */
  isComplete: boolean;
}

export default function WebhookMappingStep({
  stagingWebhooks,
  productionWebhooks,
  globalWebhooks,
  mappings,
  onMappingsChange,
  isComplete,
}: WebhookMappingStepProps) {
  // Handle action change for a webhook
  const handleActionChange = (stagingId: string, action: string) => {
    const newMappings = {
      ...mappings,
      [stagingId]: { action, targetId: undefined },
    };
    onMappingsChange(newMappings);
  };

  // Handle target webhook selection
  const handleTargetChange = (stagingId: string, targetId: string) => {
    const newMappings = {
      ...mappings,
      [stagingId]: { ...mappings[stagingId], targetId },
    };
    onMappingsChange(newMappings);
  };

  // Build options for production webhook select
  const getProductionOptions = () => {
    // Include both production-scoped AND global webhooks
    // Global webhooks work in all environments, so they're valid for production
    const allAvailableWebhooks = [...productionWebhooks, ...globalWebhooks];

    return allAvailableWebhooks.map(w => ({
      value: w.webhookId,
      label: (
        <Space>
          <ApiOutlined style={{ color: '#722ed1' }} />
          <span>{w.displayName}</span>
          <EnvironmentBadge environmentId={w.environmentId as any} compact />
        </Space>
      ),
    }));
  };

  const columns: ColumnsType<WebhookMappingItem> = [
    {
      title: 'Staging Webhook',
      key: 'staging',
      width: 250,
      render: (_, record) => (
        <Space direction="vertical" size={0}>
          <Space>
            <ApiOutlined style={{ color: '#722ed1' }} />
            <Text strong>{record.stagingWebhookName}</Text>
          </Space>
          <Text type="secondary" style={{ fontSize: '11px' }}>
            {record.stagingWebhookId}
          </Text>
        </Space>
      ),
    },
    {
      title: '',
      key: 'arrow',
      width: 50,
      align: 'center',
      render: () => <ArrowRightOutlined style={{ color: '#8c8c8c' }} />,
    },
    {
      title: 'Mapping Action',
      key: 'action',
      width: 200,
      render: (_, record) => {
        const currentMapping = mappings[record.stagingWebhookId] || { action: 'use_existing' };

        // Only "Use existing" is allowed for webhooks
        // "Create new" and "Make global" are removed because:
        // - Webhooks must be created and verified in Settings → Webhooks first
        // - Webhook URLs are typically environment-specific (staging vs production endpoints)
        return (
          <Space direction="vertical" size={4}>
            <Radio.Group
              value="use_existing"
              size="small"
            >
              <Space direction="vertical" size={4}>
                <Tooltip title="Link to an existing production webhook. Webhooks must be created in Settings → Webhooks first.">
                  <Radio value="use_existing" checked>
                    <Space size={4}>
                      <LinkOutlined />
                      <span>Use existing</span>
                    </Space>
                  </Radio>
                </Tooltip>
              </Space>
            </Radio.Group>
            <Text type="secondary" style={{ fontSize: '11px' }}>
              Create production webhooks in Settings → Webhooks
            </Text>
          </Space>
        );
      },
    },
    {
      title: 'Production Target',
      key: 'target',
      render: (_, record) => {
        const currentMapping = mappings[record.stagingWebhookId] || { action: 'use_existing' };

        // Only "use_existing" is available - show select for production webhook
        const options = getProductionOptions();
        const hasOptions = options.length > 0;

        if (!hasOptions) {
          return (
            <Alert
              type="warning"
              showIcon
              message={
                <Text style={{ fontSize: '11px' }}>
                  No production webhooks available. Create one in Settings → Webhooks first.
                </Text>
              }
              style={{ padding: '4px 8px' }}
            />
          );
        }

        return (
          <Select
            placeholder="Select production webhook..."
            style={{ width: '100%', minWidth: 200 }}
            options={options}
            value={currentMapping.targetId}
            onChange={value => handleTargetChange(record.stagingWebhookId, value)}
            showSearch
            filterOption={(input, option) =>
              (option?.label?.toString() || '').toLowerCase().includes(input.toLowerCase())
            }
          />
        );
      },
    },
  ];

  if (stagingWebhooks.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={
          <Space direction="vertical">
            <Text>No staging-scoped webhooks to map</Text>
            <Text type="secondary">
              All webhooks are either global or already have production equivalents.
            </Text>
          </Space>
        }
      />
    );
  }

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert
        message="Map Staging Webhooks to Production"
        description="Staging webhooks must be mapped to existing production webhooks. Production webhooks should be created and verified in Settings → Webhooks before promotion. This ensures production webhook URLs point to your production systems."
        type="info"
        showIcon
      />

      <Table
        columns={columns}
        dataSource={stagingWebhooks}
        rowKey="stagingWebhookId"
        pagination={false}
        size="middle"
      />

      {!isComplete && (
        <Alert
          message="Incomplete Mappings"
          description="Some webhooks using 'Use existing' action don't have a target selected. Please complete all mappings before proceeding."
          type="warning"
          showIcon
        />
      )}
    </Space>
  );
}
