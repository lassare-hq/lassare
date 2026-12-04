/**
 * Role Badge Component
 *
 * Visual badge for displaying user roles with appropriate icons and colors.
 *
 * Features:
 * - Color-coded badges (admin/developer/coder)
 * - Icon representation
 * - Tooltip with role description
 */

'use client';

import React from 'react';
import { Tag, Tooltip } from 'antd';
import { CrownOutlined, CodeOutlined, RobotOutlined } from '@ant-design/icons';

interface RoleBadgeProps {
  role: 'admin' | 'developer' | 'coder';
  showTooltip?: boolean;
}

const ROLE_CONFIG = {
  admin: {
    color: '#faad14',
    bgColor: '#fffbe6',
    borderColor: '#ffe58f',
    icon: <CrownOutlined />,
    label: 'Admin',
    description: 'Full access to all environments, team management, and company settings',
  },
  developer: {
    color: '#1890ff',
    bgColor: '#e6f7ff',
    borderColor: '#91d5ff',
    icon: <CodeOutlined />,
    label: 'Developer',
    description: 'Limited access based on assigned environments',
  },
  coder: {
    color: '#722ed1',
    bgColor: '#f9f0ff',
    borderColor: '#d3adf7',
    icon: <RobotOutlined />,
    label: 'Coder',
    description: 'MCP ask tool access only - for AI coding assistants',
  },
};

export default function RoleBadge({ role, showTooltip = true }: RoleBadgeProps): React.JSX.Element {
  const config = ROLE_CONFIG[role];

  const badge = (
    <Tag
      icon={config.icon}
      style={{
        color: config.color,
        background: config.bgColor,
        borderColor: config.borderColor,
        fontWeight: 500,
      }}
    >
      {config.label}
    </Tag>
  );

  if (!showTooltip) {
    return badge;
  }

  return (
    <Tooltip title={config.description} placement="top">
      {badge}
    </Tooltip>
  );
}
