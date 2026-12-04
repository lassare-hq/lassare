/**
 * Usage Progress Bar Component
 *
 * Color-coded progress bar for usage visualization.
 *
 * Features:
 * - Color coding based on percentage (green/yellow/orange/red)
 * - Usage count display
 * - Percentage display
 * - Accessible ARIA labels
 *
 * Color Thresholds:
 * - 0-59%: Green (success)
 * - 60-79%: Yellow (warning)
 * - 80-89%: Orange (critical)
 * - 90-100%: Red (danger)
 */

'use client';

import React from 'react';
import { Progress, Space, Typography } from 'antd';

const { Text } = Typography;

interface UsageProgressBarProps {
  usage: number;
  limit: number;
  percentage: number;
  type?: 'daily' | 'monthly';
}

export default function UsageProgressBar({
  usage,
  limit,
  percentage,
  type = 'daily',
}: UsageProgressBarProps): React.JSX.Element {
  // Determine color based on usage percentage
  const getColor = (pct: number): string => {
    if (pct >= 90) return '#ff4d4f'; // Red (danger)
    if (pct >= 80) return '#ff7a45'; // Orange (critical)
    if (pct >= 60) return '#faad14'; // Yellow (warning)
    return '#52c41a'; // Green (success)
  };

  // Determine status text
  const getStatus = (pct: number): string => {
    if (pct >= 100) return 'Limit reached';
    if (pct >= 90) return 'Critical';
    if (pct >= 80) return 'High usage';
    if (pct >= 60) return 'Moderate';
    return 'Normal';
  };

  const color = getColor(percentage);
  const status = getStatus(percentage);

  return (
    <div
      style={{ margin: '12px 0' }}
      aria-label={`${type} usage: ${usage} of ${limit} requests (${percentage}%)`}
    >
      <Space
        style={{
          width: '100%',
          justifyContent: 'space-between',
          marginBottom: '8px',
        }}
      >
        <Text strong style={{ fontSize: '14px' }}>
          {usage.toLocaleString()} / {limit.toLocaleString()} requests
        </Text>
        <Text
          style={{
            fontSize: '14px',
            color: color,
            fontWeight: 500,
          }}
        >
          {percentage.toFixed(1)}%
        </Text>
      </Space>

      <Progress
        percent={Math.min(percentage, 100)}
        strokeColor={color}
        trailColor="#f0f0f0"
        showInfo={false}
        strokeWidth={12}
        status={percentage >= 100 ? 'exception' : 'normal'}
        aria-label={`Progress: ${percentage}%`}
      />

      {percentage >= 60 && (
        <Text
          type={percentage >= 90 ? 'danger' : 'warning'}
          style={{ fontSize: '12px', marginTop: '4px', display: 'block' }}
        >
          {status}
          {percentage >= 100 && ' - API requests are blocked'}
        </Text>
      )}
    </div>
  );
}
