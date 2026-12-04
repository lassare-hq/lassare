'use client';

/**
 * Pending Closure Banner
 *
 * Displays a warning banner when the company account is pending closure.
 * Shows days until permanent deletion with a link to cancel.
 *
 * Used in:
 * - Layout.tsx - via PendingClosureBannerAuto
 * - Company settings page - via PendingClosureBanner with props
 */

import React, { useEffect } from 'react';
import { Alert, Button, Space, Typography } from 'antd';
import { WarningOutlined, ClockCircleOutlined } from '@ant-design/icons';
import Link from 'next/link';
import { useAuth } from '@/contexts/AuthContext';

const { Text } = Typography;

interface PendingClosureBannerProps {
  closureEffectiveAt: string;
  daysUntilDeletion: number;
  closureRequestedAt: string;
  onCancel?: () => void;
  showCancelButton?: boolean;
}

export default function PendingClosureBanner({
  closureEffectiveAt,
  daysUntilDeletion,
  closureRequestedAt,
  onCancel,
  showCancelButton = true,
}: PendingClosureBannerProps) {
  const formatDate = (dateString: string) => {
    try {
      return new Date(dateString).toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
      });
    } catch {
      return dateString;
    }
  };

  const getUrgencyType = (): 'warning' | 'error' => {
    if (daysUntilDeletion <= 7) {
      return 'error';
    }
    return 'warning';
  };

  const message = daysUntilDeletion <= 0
    ? 'Account Scheduled for Deletion Today'
    : `Account Closure Pending - ${daysUntilDeletion} day${daysUntilDeletion !== 1 ? 's' : ''} until deletion`;

  return (
    <Alert
      type={getUrgencyType()}
      showIcon
      icon={<WarningOutlined />}
      banner
      message={
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%' }}>
          <Space size="middle" wrap>
            <Text strong>{message}</Text>
            <Text type="secondary">
              <ClockCircleOutlined /> Permanent deletion: {formatDate(closureEffectiveAt)}
            </Text>
          </Space>
          {showCancelButton && (
            <Link href="/settings/company#close-account">
              <Button type="primary" size="small" onClick={onCancel}>
                Cancel Closure
              </Button>
            </Link>
          )}
        </div>
      }
      style={{ marginBottom: 16 }}
    />
  );
}

/**
 * Auto-fetching version for use in layout.
 * Fetches company data and shows banner only if pending closure.
 * Listens for 'closureStatusChanged' custom event to refresh.
 */
export function PendingClosureBannerAuto(): React.JSX.Element | null {
  const { user, refreshUser } = useAuth();

  useEffect(() => {
    // Listen for closure status changes from other components
    const handleClosureStatusChanged = () => {
      refreshUser();
    };

    window.addEventListener('closureStatusChanged', handleClosureStatusChanged);
    return () => {
      window.removeEventListener('closureStatusChanged', handleClosureStatusChanged);
    };
  }, [refreshUser]);

  // Only show if company is pending closure
  if (!user?.company || user.company.status !== 'pending_closure') {
    return null;
  }

  return (
    <PendingClosureBanner
      closureEffectiveAt={user.company.closureEffectiveAt || ''}
      daysUntilDeletion={user.company.daysUntilDeletion ?? 30}
      closureRequestedAt={user.company.closureRequestedAt || ''}
      showCancelButton={true}
    />
  );
}

/**
 * Dispatch event to notify banner of closure status change.
 * Call this after initiating or cancelling closure.
 */
export function notifyClosureStatusChanged(): void {
  window.dispatchEvent(new Event('closureStatusChanged'));
}
