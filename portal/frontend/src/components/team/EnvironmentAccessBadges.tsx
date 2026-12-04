/**
 * Environment Access Badges Component
 *
 * Display user's accessible environments as badges.
 *
 * Shows which environments (staging, production) a user can access.
 * Used in team member list and user profile pages.
 *
 * Features:
 * - Color-coded badges (staging=blue, production=green)
 * - Tooltip with description
 * - Responsive design
 * - Accessible (ARIA labels)
 */

import React from 'react';
import { Tag, Tooltip } from 'antd';
import { EnvironmentOutlined } from '@ant-design/icons';

export interface EnvironmentAccessBadgesProps {
  /**
   * List of environments the user can access
   * Example: ["staging", "production"]
   */
  environmentAccess: string[];

  /**
   * Optional: Show icon before each badge
   */
  showIcon?: boolean;

  /**
   * Optional: Size of badges
   */
  size?: 'small' | 'default';
}

/**
 * Display environment access badges for a user.
 *
 * @example
 * ```tsx
 * <EnvironmentAccessBadges
 *   environmentAccess={["staging", "production"]}
 *   showIcon={true}
 * />
 * ```
 */
export const EnvironmentAccessBadges: React.FC<EnvironmentAccessBadgesProps> = ({
  environmentAccess,
  showIcon = false,
  size = 'default',
}) => {
  // Environment configuration (only staging and production)
  const environmentConfig: Record<string, { color: string; label: string; description: string }> = {
    staging: {
      color: 'blue',
      label: 'Staging',
      description: 'Access to staging environment for pre-production testing',
    },
    production: {
      color: 'green',
      label: 'Production',
      description: 'Access to live production environment',
    },
  };

  // Handle empty access list
  if (!environmentAccess || environmentAccess.length === 0) {
    return (
      <Tag color="red" aria-label="No environment access">
        No Access
      </Tag>
    );
  }

  // Sort environments by priority (staging → production)
  const sortedEnvironments = [...environmentAccess].sort((a, b) => {
    const order = ['staging', 'production'];
    return order.indexOf(a) - order.indexOf(b);
  });

  return (
    <div
      style={{ display: 'inline-flex', gap: '4px', flexWrap: 'wrap' }}
      role="list"
      aria-label="Environment access"
    >
      {sortedEnvironments.map(env => {
        const config = environmentConfig[env] || {
          color: 'default',
          label: env,
          description: `Access to ${env} environment`,
        };

        return (
          <Tooltip key={env} title={config.description}>
            <Tag
              color={config.color}
              icon={showIcon ? <EnvironmentOutlined /> : undefined}
              aria-label={`${config.label} environment access`}
              style={{
                fontSize: size === 'small' ? '12px' : '14px',
                marginBottom: 0,
              }}
            >
              {config.label}
            </Tag>
          </Tooltip>
        );
      })}
    </div>
  );
};

/**
 * Compact version for table cells
 */
export const EnvironmentAccessBadgesCompact: React.FC<EnvironmentAccessBadgesProps> = props => {
  return <EnvironmentAccessBadges {...props} size="small" />;
};

export default EnvironmentAccessBadges;
