'use client';

/**
 * EnvironmentBadge Component
 *
 * Displays environment scope for approvers and webhooks.
 * Used in Approver Directory, Webhook settings, and Policy assignment.
 */

import { Tag, Tooltip } from 'antd';
import { GlobalOutlined, ExperimentOutlined, RocketOutlined } from '@ant-design/icons';
import { EnvironmentId, getEnvironmentLabel, getEnvironmentColor } from '@/types/approver';

interface EnvironmentBadgeProps {
  environmentId: EnvironmentId | undefined;
  /** Show compact version (icon only) */
  compact?: boolean;
  /** Show tooltip on hover */
  showTooltip?: boolean;
  /** Additional CSS class */
  className?: string;
}

/**
 * Get icon for environment type
 * CENTRAL SOURCE OF TRUTH for environment icons - modify only here!
 *
 * Icon choices:
 * - Staging: ExperimentOutlined (test/experimental environment)
 * - Production: RocketOutlined (launched/live environment)
 * - Global/All: GlobalOutlined (available everywhere)
 */
export function getEnvironmentIcon(environmentId: EnvironmentId | undefined) {
  switch (environmentId) {
    case 'staging':
      return <ExperimentOutlined />;
    case 'production':
      return <RocketOutlined />;
    case null:
    case undefined:
    default:
      return <GlobalOutlined />;
  }
}

/**
 * Get tooltip description for environment
 */
function getEnvironmentTooltip(environmentId: EnvironmentId | undefined): string {
  switch (environmentId) {
    case 'staging':
      return 'Available only in staging projects';
    case 'production':
      return 'Available only in production projects';
    case null:
    case undefined:
    default:
      return 'Available in all environments';
  }
}

export default function EnvironmentBadge({
  environmentId,
  compact = false,
  showTooltip = true,
  className,
}: EnvironmentBadgeProps) {
  const label = getEnvironmentLabel(environmentId);
  const color = getEnvironmentColor(environmentId);
  const icon = getEnvironmentIcon(environmentId);
  const tooltip = getEnvironmentTooltip(environmentId);

  const tagContent = compact ? (
    icon
  ) : (
    <>
      {icon}
      <span style={{ marginLeft: 4 }}>{label}</span>
    </>
  );

  const tag = (
    <Tag
      color={color}
      className={className}
      style={{ verticalAlign: 'middle' }}
    >
      {tagContent}
    </Tag>
  );

  if (showTooltip) {
    return <Tooltip title={tooltip}>{tag}</Tooltip>;
  }

  return tag;
}

/**
 * Environment filter options for dropdowns/selects
 */
export const ENVIRONMENT_OPTIONS = [
  { value: '', label: 'All Environments', icon: <GlobalOutlined /> },
  { value: 'staging', label: 'Staging', icon: <ExperimentOutlined /> },
  { value: 'production', label: 'Production', icon: <RocketOutlined /> },
];

/**
 * Environment options for create/edit forms
 */
export const ENVIRONMENT_CREATE_OPTIONS = [
  { value: null, label: 'All Environments (Global)', description: 'Available in both staging and production' },
  { value: 'staging', label: 'Staging Only', description: 'Only available in staging projects' },
  { value: 'production', label: 'Production Only', description: 'Only available in production projects' },
];
