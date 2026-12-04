'use client';

/**
 * ApproverMappingStep Component
 * Updated: Phase 48 - Wizard hardening
 * Updated: Phase 51 - Approver type enforcement
 *
 * Step in the promotion wizard for mapping staging approvers to production approvers.
 * Shows staging approvers that need to be mapped and allows selection of:
 * - Use existing production approver (only verified approvers shown)
 * - Make approver global (Person approvers only)
 *
 * Phase 48 changes:
 * - "Create new" option removed entirely - approvers must be created in
 *   Settings → Approvers first, then mapped via "Use existing"
 * - "Use existing": Only shows verified approvers
 * - "Make Global": Only available for Person approvers (system approvers must
 *   use existing because webhook URLs are environment-specific)
 *
 * Type-safe mapping
 * - Person staging approvers only show Person production approvers
 * - System staging approvers only show System production approvers
 * - This prevents creating policies that mix Person and System approvers
 */

import {
  Table,
  Select,
  Radio,
  Space,
  Typography,
  Alert,
  Tooltip,
  Empty,
} from 'antd';
import {
  UserOutlined,
  ApiOutlined,
  ArrowRightOutlined,
  LinkOutlined,
  GlobalOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text } = Typography;

export interface ApproverMappingItem {
  stagingApproverId: string;
  stagingApproverName: string;
  stagingApproverType: 'person' | 'system';
  stagingEnvironment: string | null;
  // Mapping selection
  action: 'use_existing' | 'create_new' | 'make_global';
  productionApproverId?: string | null;
  productionApproverName?: string | null;
  // Email verification status
  emailChannelsVerified?: boolean;
  unverifiedEmails?: string[];
}

interface ProductionApprover {
  approverId: string;
  displayName: string;
  approverType: string;
  status: string;
  environmentId?: string | null;
}

interface ApproverMappingStepProps {
  /** Staging approvers that need mapping */
  stagingApprovers: ApproverMappingItem[];
  /** Available production approvers to map to */
  productionApprovers: ProductionApprover[];
  /** Global approvers (available in all environments) */
  globalApprovers: ProductionApprover[];
  /** Current mapping selections */
  mappings: Record<string, { action: string; targetId?: string }>;
  /** Callback when mappings change */
  onMappingsChange: (mappings: Record<string, { action: string; targetId?: string }>) => void;
  /** Whether all required mappings are complete */
  isComplete: boolean;
}

export default function ApproverMappingStep({
  stagingApprovers,
  productionApprovers,
  globalApprovers,
  mappings,
  onMappingsChange,
  isComplete,
}: ApproverMappingStepProps) {
  // Handle action change for an approver
  const handleActionChange = (stagingId: string, action: string) => {
    const newMappings = {
      ...mappings,
      [stagingId]: { action, targetId: undefined },
    };
    onMappingsChange(newMappings);
  };

  // Handle target approver selection
  const handleTargetChange = (stagingId: string, targetId: string) => {
    const newMappings = {
      ...mappings,
      [stagingId]: { ...mappings[stagingId], targetId },
    };
    onMappingsChange(newMappings);
  };

  // Build options for production approver select
  const getProductionOptions = (stagingApprover: ApproverMappingItem) => {
    // Include both production-scoped AND global approvers
    // Global approvers work in all environments, so they're valid for production
    const allAvailableApprovers = [...productionApprovers, ...globalApprovers];

    // Filter to same type to prevent mixed Person/System policies
    // 1. Same type (person/system) - Person→Person, System→System only
    // 2. Only verified approvers (unverified can't receive notifications)
    const compatibleApprovers = allAvailableApprovers.filter(
      a => a.approverType === stagingApprover.stagingApproverType && a.status === 'verified'
    );

    return compatibleApprovers.map(a => ({
      value: a.approverId,
      label: (
        <Space>
          {a.approverType === 'system' ? <ApiOutlined /> : <UserOutlined />}
          <span>{a.displayName}</span>
          <EnvironmentBadge environmentId={a.environmentId as any} compact />
        </Space>
      ),
    }));
  };

  const columns: ColumnsType<ApproverMappingItem> = [
    {
      title: 'Staging Approver',
      key: 'staging',
      width: 250,
      render: (_, record) => (
        <Space direction="vertical" size={0}>
          <Space>
            {record.stagingApproverType === 'system' ? (
              <ApiOutlined style={{ color: '#722ed1' }} />
            ) : (
              <UserOutlined style={{ color: '#1890ff' }} />
            )}
            <Text strong>{record.stagingApproverName}</Text>
            <EnvironmentBadge environmentId={record.stagingEnvironment as any} compact />
          </Space>
          <Text type="secondary" style={{ fontSize: '11px' }}>
            {record.stagingApproverId}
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
      width: 220,
      render: (_, record) => {
        // Get count of available verified approvers for "Use existing"
        const verifiedOptions = getProductionOptions(record);
        const hasVerifiedOptions = verifiedOptions.length > 0;

        // System approvers can ONLY use "Use Existing" - webhook URLs are environment-specific
        const isSystemApprover = record.stagingApproverType === 'system';
        const isAlreadyGlobal = record.stagingEnvironment === null;

        // Default action: system approvers default to use_existing (or empty if no options)
        // Person approvers default to make_global
        const defaultAction = isSystemApprover
          ? (hasVerifiedOptions ? 'use_existing' : '')
          : 'make_global';
        const currentMapping = mappings[record.stagingApproverId] || { action: defaultAction };

        // For system approvers with no production options, show a warning
        if (isSystemApprover && !hasVerifiedOptions) {
          return (
            <Alert
              type="warning"
              message="No production system approvers"
              description="Create a production system approver in Settings → Approvers first, then map here."
              showIcon
            />
          );
        }

        return (
          <Space direction="vertical" size={4}>
            <Radio.Group
              value={currentMapping.action}
              onChange={e => handleActionChange(record.stagingApproverId, e.target.value)}
              size="small"
            >
              <Space direction="vertical" size={4}>
                {/* "Create new" removed entirely - approvers must be created
                    in Settings → Approvers first, then mapped via "Use existing" */}
                <Radio value="use_existing" disabled={!hasVerifiedOptions}>
                  <Tooltip title={hasVerifiedOptions
                    ? "Link to an existing production approver"
                    : "No verified production approvers available"}>
                    <Space size={4}>
                      <LinkOutlined />
                      <span>Use existing</span>
                    </Space>
                  </Tooltip>
                </Radio>
                {/* "Make Global" only available for Person approvers - system approvers
                    must use existing because webhook URLs are environment-specific */}
                {!isSystemApprover && (
                  <Tooltip title={isAlreadyGlobal
                    ? "Use this global approver (already available in all environments)"
                    : "Make this approver available in all environments"}>
                    <Radio value="make_global">
                      <Space size={4}>
                        <GlobalOutlined />
                        <span>{isAlreadyGlobal ? 'Use global' : 'Make global'}</span>
                      </Space>
                    </Radio>
                  </Tooltip>
                )}
              </Space>
            </Radio.Group>
          </Space>
        );
      },
    },
    {
      title: 'Production Target',
      key: 'target',
      render: (_, record) => {
        const currentMapping = mappings[record.stagingApproverId] || { action: 'make_global' };

        if (currentMapping.action === 'make_global') {
          // Show "Will use" for existing global approvers, "Will update to" for making new global
          const isAlreadyGlobal = record.stagingEnvironment === null;
          return (
            <Space direction="vertical" size={0} style={{ width: '100%' }}>
              <Text type="secondary" style={{ fontSize: '12px' }}>{isAlreadyGlobal ? 'Will use:' : 'Will update to:'}</Text>
              <Space size={4} style={{ width: '100%', justifyContent: 'space-between' }}>
                {isAlreadyGlobal && (
                  <Text strong>
                    {record.stagingApproverName}
                  </Text>
                )}
                <EnvironmentBadge environmentId={null} />
              </Space>
            </Space>
          );
        }

        // Use existing - show select
        const options = getProductionOptions(record);
        return (
          <Select
            placeholder="Select production approver..."
            style={{ width: '100%', minWidth: 200 }}
            options={options}
            value={currentMapping.targetId}
            onChange={value => handleTargetChange(record.stagingApproverId, value)}
            showSearch
            filterOption={(input, option) =>
              (option?.label?.toString() || '').toLowerCase().includes(input.toLowerCase())
            }
          />
        );
      },
    },
  ];

  if (stagingApprovers.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={
          <Space direction="vertical">
            <Text>No staging-scoped approvers to map</Text>
            <Text type="secondary">
              All approvers are either global or already have production equivalents.
            </Text>
          </Space>
        }
      />
    );
  }

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Alert
        message="Map Approvers to Production"
        description="Choose how each approver should be handled in production. Staging approvers can be made global or linked to existing production approvers. Global approvers can be used as-is or replaced with production-specific ones."
        type="info"
        showIcon
      />

      <Table
        columns={columns}
        dataSource={stagingApprovers}
        rowKey="stagingApproverId"
        pagination={false}
        size="middle"
      />

      {!isComplete && (
        <Alert
          message="Incomplete Mappings"
          description="Some approvers need configuration. Please complete all mappings: 'Use existing' requires selecting a production approver."
          type="warning"
          showIcon
        />
      )}
    </Space>
  );
}
