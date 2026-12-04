/**
 * Edit Policy Modal
 *
 * Modal for editing an existing approval policy.
 *
 * Features:
 * - Edit display name and description
 * - Update approvers
 * - Show approver type (person/system) in selector
 * - Enforce type exclusivity (Person OR System, not mixed)
 * - Escalation targets must be Person only
 * - System policies require escalation (blocking)
 * - Person policies without escalation show warning
 * - Change urgency level
 * - Modify escalation configuration
 * - Toggle default status
 */

'use client';

import React, { useState, useEffect } from 'react';
import {
  Modal,
  Form,
  Input,
  Button,
  App,
  Space,
  Typography,
  Divider,
  Select,
  Switch,
  Spin,
  Tag,
  Tooltip,
  Alert,
} from 'antd';
import {
  EditOutlined,
  UserOutlined,
  ApiOutlined,
  WarningOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons';
import api from '@/services/api-client';
import type {
  Approver,
  ApproverListResponse,
  Policy,
  UrgencyLevel,
} from '@/types/approver';
import { isSystemApprover, isApproverEnvironmentCompatible } from '@/types/approver';
import EnvironmentBadge from '@/components/EnvironmentBadge';

const { Text } = Typography;
const { TextArea } = Input;

interface EditPolicyModalProps {
  policy: Policy | null;
  projectId: string;
  /** Project environment for filtering compatible approvers */
  projectEnvironment?: 'staging' | 'production';
  open: boolean;
  onCancel: () => void;
  onSuccess: () => void;
  /** View-only mode (no editing allowed) */
  readOnly?: boolean;
}

interface PolicyFormData {
  displayName: string;
  description?: string;
  approvers: string[];
  urgency: UrgencyLevel;
  reminderEnabled: boolean;
  isDefault: boolean;
  enableEscalation: boolean;
  escalationApprover?: string;  // Single escalation approver
}

/**
 * Urgency timing configuration
 * - Reminder @ 50% of expiry window
 * - Escalation @ 80% of expiry window
 */
const URGENCY_TIMING: Record<string, { expireMinutes: number; label: string; color: string }> = {
  critical: { expireMinutes: 15, label: 'Critical (15 min)', color: 'red' },
  standard: { expireMinutes: 150, label: 'Standard (2.5 hrs)', color: 'blue' },
  extended: { expireMinutes: 2880, label: 'Extended (48 hrs)', color: 'green' },
};

const URGENCY_OPTIONS = Object.entries(URGENCY_TIMING).map(([value, config]) => ({
  value,
  label: config.label,
  // Critical: no reminder, escalation at 50%. Standard/Extended: reminder at 50%, escalation at 80%
  description: value === 'critical'
    ? `No reminder, Escalation @ ${formatMinutes(config.expireMinutes * 0.5)}`
    : `Reminder @ ${formatMinutes(config.expireMinutes * 0.5)}, Escalation @ ${formatMinutes(config.expireMinutes * 0.8)}`,
  color: config.color,
}));

/** Format minutes to human-readable string */
function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${Math.round(minutes)} min`;
  if (minutes < 1440) return `${(minutes / 60).toFixed(1).replace('.0', '')} hrs`;
  return `${(minutes / 1440).toFixed(1).replace('.0', '')} days`;
}

// Policy approver type classification
type PolicyApproverType = 'none' | 'person' | 'system';

export default function EditPolicyModal({
  policy,
  projectId,
  projectEnvironment,
  open,
  onCancel,
  onSuccess,
  readOnly = false,
}: EditPolicyModalProps): React.JSX.Element {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [loading, setLoading] = useState(false);
  const [verifiedApprovers, setVerifiedApprovers] = useState<Approver[]>([]);
  const [loadingApprovers, setLoadingApprovers] = useState(false);
  const [enableEscalation, setEnableEscalation] = useState(false);
  const [fetchedEnvironment, setFetchedEnvironment] = useState<'staging' | 'production' | undefined>(undefined);
  // Track policy type based on selected approvers
  const [policyApproverType, setPolicyApproverType] = useState<PolicyApproverType>('none');
  // Track if escalation warning was dismissed
  const [escalationWarningDismissed, setEscalationWarningDismissed] = useState(false);

  // Use provided environment or fetched environment
  const effectiveEnvironment = projectEnvironment || fetchedEnvironment;

  // System policies require escalation - auto-enable and lock
  const isSystemPolicy = policyApproverType === 'system';
  const escalationRequired = isSystemPolicy;

  // Show warning for Person policies without escalation
  const showEscalationWarning = policyApproverType === 'person' && !enableEscalation && !escalationWarningDismissed;

  // Determine policy type when approvers change
  const handleApproversChange = (selectedApproverIds: string[]) => {
    if (selectedApproverIds.length === 0) {
      setPolicyApproverType('none');
      return;
    }

    const hasSystem = selectedApproverIds.some(id => {
      const approver = verifiedApprovers.find(a => a.approverId === id);
      return approver && isSystemApprover(approver);
    });

    const hasPerson = selectedApproverIds.some(id => {
      const approver = verifiedApprovers.find(a => a.approverId === id);
      return approver && !isSystemApprover(approver);
    });

    if (hasSystem) {
      setPolicyApproverType('system');
      // Auto-enable escalation for System policies
      setEnableEscalation(true);
    } else if (hasPerson) {
      setPolicyApproverType('person');
    } else {
      setPolicyApproverType('none');
    }
  };

  // Fetch project environment and approvers when modal opens
  useEffect(() => {
    if (open) {
      fetchVerifiedApprovers();
      // Fetch project environment if not provided
      if (!projectEnvironment && projectId) {
        fetchProjectEnvironment();
      }
    }
  }, [open, projectId, projectEnvironment]);

  const fetchProjectEnvironment = async () => {
    try {
      const response = await api.get<{ environmentId?: string }>(`/projects/${projectId}`);
      const envId = response.data.environmentId;
      if (envId === 'staging' || envId === 'production') {
        setFetchedEnvironment(envId);
      }
    } catch (error) {
      console.error('Failed to fetch project environment:', error);
    }
  };

  // Initialize form when policy changes
  useEffect(() => {
    if (policy && open) {
      const hasEscalation = !!(policy.escalation && policy.escalation.approvers?.length);
      setEnableEscalation(hasEscalation);
      setEscalationWarningDismissed(false);

      // Determine policy type from existing approvers
      // Note: We need verifiedApprovers to be loaded to determine type accurately
      // If hasSystemApprover is set on policy, use that as quick indicator
      if (policy.hasSystemApprover) {
        setPolicyApproverType('system');
      } else if (policy.approvers?.length > 0) {
        setPolicyApproverType('person');
      } else {
        setPolicyApproverType('none');
      }

      form.setFieldsValue({
        displayName: policy.displayName,
        description: policy.description || '',
        approvers: policy.approvers,
        urgency: policy.urgency,
        reminderEnabled: policy.reminderEnabled ?? true,
        isDefault: policy.isDefault,
        escalationApprover: policy.escalation?.approvers?.[0] || undefined,
      });
    }
  }, [policy, open, form]);

  const fetchVerifiedApprovers = async () => {
    setLoadingApprovers(true);
    try {
      const response = await api.get<ApproverListResponse>('/approvers', {
        params: { status: 'verified' },
      });
      setVerifiedApprovers(response.data.approvers);
    } catch (error: any) {
      message.error('Failed to load approvers');
      console.error('Failed to load approvers:', error);
    } finally {
      setLoadingApprovers(false);
    }
  };

  const handleSubmit = async (values: PolicyFormData) => {
    if (!policy) return;

    setLoading(true);
    try {
      const payload: any = {
        displayName: values.displayName,
        description: values.description,
        approvers: values.approvers,
        urgency: values.urgency,
        reminderEnabled: values.reminderEnabled,
        isDefault: values.isDefault,
      };

      if (enableEscalation && values.escalationApprover) {
        payload.escalation = {
          approvers: [values.escalationApprover],  // API expects array
        };
      } else {
        payload.escalation = null;
      }

      await api.put(`/projects/${projectId}/policies/${policy.policyId}`, payload);

      message.success('Policy updated successfully');
      onSuccess();
    } catch (error: any) {
      // Handle validation errors with field details
      if (error.details?.validation_errors?.length > 0) {
        const validationErrors = error.details.validation_errors;
        const firstError = validationErrors[0];
        const fieldName = firstError.field?.replace('body.', '') || 'field';
        message.error(`Validation error: ${fieldName} - ${firstError.message}`);
      } else if (error.message?.includes('approver')) {
        message.error(error.message);
      } else {
        message.error(error.message || 'Failed to update policy');
      }
      console.error('Failed to update policy:', error);
    } finally {
      setLoading(false);
    }
  };

  const handleCancel = () => {
    form.resetFields();
    setEnableEscalation(false);
    setPolicyApproverType('none');
    setEscalationWarningDismissed(false);
    onCancel();
  };

  // Show type indicator, filter by environment, enforce type exclusivity
  const approverOptions = verifiedApprovers
    // Filter out incompatible approvers (hide instead of disable)
    .filter(a => !effectiveEnvironment || isApproverEnvironmentCompatible(a, effectiveEnvironment))
    .map(a => {
      const isSystem = isSystemApprover(a);
      const typeLabel = isSystem ? 'System' : 'Person';
      const typeIcon = isSystem ? <ApiOutlined /> : <UserOutlined />;
      const typeColor = isSystem ? 'orange' : 'blue';

      // Disable approvers of incompatible type
      let disabled = false;
      let disabledReason = '';
      if (policyApproverType === 'person' && isSystem) {
        disabled = true;
        disabledReason = 'Cannot mix Person and System approvers in the same policy';
      } else if (policyApproverType === 'system' && !isSystem) {
        disabled = true;
        disabledReason = 'Cannot mix Person and System approvers in the same policy';
      } else if (policyApproverType === 'system' && isSystem) {
        // System policies can only have 1 approver - disable other System approvers
        const currentApprovers = form.getFieldValue('approvers') || [];
        if (currentApprovers.length > 0 && !currentApprovers.includes(a.approverId)) {
          disabled = true;
          disabledReason = 'System Approver policies can only have one approver';
        }
      }

      return {
        value: a.approverId,
        disabled,
        label: (
          <Tooltip title={disabled ? disabledReason : undefined}>
            <Space size={8} style={{ width: '100%', justifyContent: 'space-between', opacity: disabled ? 0.5 : 1 }}>
              <Space size={8}>
                {typeIcon}
                <span>{a.displayName}</span>
                {/* Type badge */}
                <Tag color={typeColor} style={{ marginLeft: 4, fontSize: '10px' }}>{typeLabel}</Tag>
              </Space>
              {/* Show environment badge with colored tag (always show, even for global) */}
              <EnvironmentBadge environmentId={a.environmentId} compact={false} showTooltip />
            </Space>
          </Tooltip>
        ),
        // Keep searchable text for filtering
        searchLabel: `${a.displayName} ${a.approverId} ${typeLabel}`,
      };
    });

  // Escalation targets must be Person approvers only
  const escalationApproverOptions = verifiedApprovers
    .filter(a => !effectiveEnvironment || isApproverEnvironmentCompatible(a, effectiveEnvironment))
    .filter(a => !isSystemApprover(a))  // Only Person approvers
    .map(a => ({
      value: a.approverId,
      label: (
        <Space size={8} style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space size={8}>
            <UserOutlined />
            <span>{a.displayName}</span>
            <Tag color="blue" style={{ marginLeft: 4, fontSize: '10px' }}>Person</Tag>
          </Space>
          <EnvironmentBadge environmentId={a.environmentId} compact={false} showTooltip />
        </Space>
      ),
      searchLabel: `${a.displayName} ${a.approverId}`,
    }));

  if (!policy) {
    return <></>;
  }

  return (
    <Modal
      open={open}
      title={
        <Space>
          <EditOutlined />
          {readOnly ? `View Policy: ${policy.displayName}` : `Edit Policy: ${policy.displayName}`}
        </Space>
      }
      onCancel={handleCancel}
      footer={
        readOnly ? (
          <Button onClick={handleCancel}>Close</Button>
        ) : (
          <Space>
            <Button onClick={handleCancel}>Cancel</Button>
            <Button type="primary" loading={loading} onClick={() => form.submit()}>
              Save Changes
            </Button>
          </Space>
        )
      }
      width={700}
    >
      <Spin spinning={loadingApprovers} tip="Loading approvers...">
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
          disabled={readOnly}
        >
          <Form.Item label="Policy ID">
          <Input value={policy.policyId} disabled />
        </Form.Item>

        <Form.Item
          label="Display Name"
          name="displayName"
          rules={[
            { required: true, message: 'Please enter a display name' },
            { max: 100, message: 'Maximum 100 characters' },
          ]}
        >
          <Input size="large" />
        </Form.Item>

        <Form.Item
          label="Description (Optional)"
          name="description"
          rules={[{ max: 500, message: 'Maximum 500 characters' }]}
        >
          <TextArea
            rows={2}
            showCount
            maxLength={500}
          />
        </Form.Item>

        <Form.Item
          label="Set as Default"
          name="isDefault"
          valuePropName="checked"
          extra="The default policy is used when no specific policy is specified"
        >
          <Switch />
        </Form.Item>

        <Divider orientation="left">Approvers</Divider>

        <Form.Item
          label={
            <Space>
              Primary Approvers
              {/* Show policy type indicator with behavior tooltip */}
              {policyApproverType === 'system' && (
                <Tooltip title="System Approvers receive webhook notifications with 4 retry attempts (0s, 5s, 15s, 45s). No reminders are sent.">
                  <Tag color="orange" style={{ cursor: 'help' }}>System Approver Policy</Tag>
                </Tooltip>
              )}
              {policyApproverType === 'person' && (
                <Tag color="blue">Person Approver Policy</Tag>
              )}
            </Space>
          }
          name="approvers"
          rules={[{ required: true, message: 'Select at least one approver', type: 'array', min: 1 }]}
          extra={
            policyApproverType === 'system'
              ? 'System Approver policies can only have one approver and require escalation'
              : 'These approvers will receive approval requests'
          }
        >
          <Select
            mode="multiple"
            placeholder="Select approvers..."
            options={approverOptions}
            loading={loadingApprovers}
            size="large"
            showSearch
            onChange={handleApproversChange}
            filterOption={(input, option) =>
              // Use searchLabel for filtering since label is now a ReactNode
              ((option as any)?.searchLabel as string)?.toLowerCase().includes(input.toLowerCase())
            }
          />
        </Form.Item>

        <Form.Item
          label="Urgency Level"
          name="urgency"
          extra="Determines timeout behavior for this policy"
        >
          <Select size="large" optionLabelProp="label">
            {URGENCY_OPTIONS.map(opt => (
              <Select.Option key={opt.value} value={opt.value} label={opt.label}>
                <Space direction="vertical" size={0}>
                  <Text strong style={{ color: opt.color === 'red' ? '#ff4d4f' : opt.color === 'blue' ? '#1890ff' : '#52c41a' }}>
                    {opt.label}
                  </Text>
                  <Text type="secondary" style={{ fontSize: '12px' }}>
                    {opt.description}
                  </Text>
                </Space>
              </Select.Option>
            ))}
          </Select>
        </Form.Item>

        <Form.Item
          label="Send Reminders"
          name="reminderEnabled"
          valuePropName="checked"
          extra="Send reminder notifications to approvers at 50% of the timeout window"
        >
          <Switch />
        </Form.Item>

        {/* Timeline Preview */}
        <Form.Item noStyle shouldUpdate={(prev, curr) =>
          prev.urgency !== curr.urgency ||
          prev.reminderEnabled !== curr.reminderEnabled
        }>
          {({ getFieldValue }) => {
            const urgency = getFieldValue('urgency') || 'standard';
            const reminderEnabled = getFieldValue('reminderEnabled') ?? true;
            const timing = URGENCY_TIMING[urgency];
            if (!timing) return null;

            // Critical: no reminder, escalation at 50%. Standard/Extended: reminder at 50%, escalation at 80%
            const isCritical = urgency === 'critical';
            const reminderAt = timing.expireMinutes * 0.5;
            const escalateAt = isCritical ? timing.expireMinutes * 0.5 : timing.expireMinutes * 0.8;

            return (
              <div style={{
                background: '#fafafa',
                border: '1px solid #d9d9d9',
                borderRadius: '6px',
                padding: '12px 16px',
                marginBottom: '24px',
              }}>
                <Text strong style={{ display: 'block', marginBottom: '8px' }}>
                  Timeline Preview
                </Text>
                <Space direction="vertical" size={4}>
                  {!isCritical && reminderEnabled && (
                    <Text type="secondary">
                      Reminder: {formatMinutes(reminderAt)}
                    </Text>
                  )}
                  {isCritical && (
                    <Text type="secondary" style={{ fontStyle: 'italic' }}>
                      No reminder (critical urgency)
                    </Text>
                  )}
                  {enableEscalation && (
                    <Text type="secondary">
                      Escalation: {formatMinutes(escalateAt)}
                    </Text>
                  )}
                  <Text type="secondary">
                    Expires: {formatMinutes(timing.expireMinutes)}
                  </Text>
                </Space>
              </div>
            );
          }}
        </Form.Item>

        <Divider orientation="left">
          <Space>
            Escalation {escalationRequired ? '(Required)' : '(Recommended)'}
            {/* Escalation behavior tooltip */}
            <Tooltip title="Escalation is triggered when all delivery attempts fail OR when timeout occurs without a decision.">
              <InfoCircleOutlined style={{ color: '#1890ff', cursor: 'help' }} />
            </Tooltip>
          </Space>
        </Divider>

        {/* Warning for Person policies without escalation */}
        {showEscalationWarning && (
          <Alert
            message="Escalation Recommended"
            description="Without escalation, requests may expire without a decision if all approvers are unreachable."
            type="warning"
            showIcon
            icon={<WarningOutlined />}
            closable
            onClose={() => setEscalationWarningDismissed(true)}
            style={{ marginBottom: '16px' }}
          />
        )}

        {/* Info for System policies about required escalation */}
        {isSystemPolicy && (
          <Alert
            message="Escalation Required for System Approvers"
            description="System Approver policies require an escalation target in case the external system fails to respond."
            type="info"
            showIcon
            style={{ marginBottom: '16px' }}
          />
        )}

        <div style={{ marginBottom: '16px' }}>
          <Tooltip title={isSystemPolicy ? 'Escalation is required for System Approver policies' : undefined}>
            <Switch
              checked={enableEscalation}
              onChange={setEnableEscalation}
              disabled={escalationRequired || readOnly}  // Locked on for System policies
            />
          </Tooltip>
          <Text style={{ marginLeft: '8px' }}>
            Enable escalation
            {escalationRequired && <Text type="secondary"> (required)</Text>}
          </Text>
        </div>

        {enableEscalation && (
          <Form.Item
            label={
              <Space>
                Escalation Approver
                {/* Indicate Person-only */}
                <Tooltip title="Only Person approvers can be escalation targets">
                  <Tag color="blue" style={{ fontSize: '10px' }}>Person Only</Tag>
                </Tooltip>
              </Space>
            }
            name="escalationApprover"
            rules={escalationRequired ? [{ required: true, message: 'Escalation approver is required for System Approver policies' }] : []}
            extra="Escalation approver receives request at 50% (critical) or 80% (standard/extended) of timeout"
          >
            <Select
              placeholder="Select escalation approver..."
              options={escalationApproverOptions}  // Person-only options
              loading={loadingApprovers}
              showSearch
              allowClear={!escalationRequired}  // Cannot clear for System policies
              filterOption={(input, option) =>
                ((option as any)?.searchLabel as string)?.toLowerCase().includes(input.toLowerCase())
              }
            />
          </Form.Item>
        )}
        </Form>
      </Spin>
    </Modal>
  );
}
