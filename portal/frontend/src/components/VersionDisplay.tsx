/**
 * Version Display Component
 * Shows build timestamp and environment info for debugging
 * Fetches version data from /version.json (generated at build time)
 */

'use client';

import React, { useState, useEffect } from 'react';
import { Tag, Tooltip } from 'antd';
import { InfoCircleOutlined } from '@ant-design/icons';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'not configured';

interface VersionInfo {
  commit: string;
  timestamp: string;
  message: string;
}

export default function VersionDisplay() {
  const [showDetails, setShowDetails] = useState(false);
  const [version, setVersion] = useState<VersionInfo | null>(null);

  useEffect(() => {
    fetch('/version.json')
      .then(res => res.json())
      .then((data: VersionInfo) => setVersion(data))
      .catch(err => console.error('Failed to fetch version:', err));
  }, []);

  if (!version) {
    return null; // Don't show anything until version is loaded
  }

  const formattedTime = new Date(version.timestamp).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

  return (
    <div style={{ position: 'fixed', bottom: 8, right: 8, zIndex: 1000 }}>
      <Tooltip
        title={
          <div style={{ fontSize: '11px' }}>
            <div><strong>Build:</strong> {formattedTime}</div>
            <div><strong>Commit:</strong> {version.commit}</div>
            <div><strong>Message:</strong> {version.message}</div>
            <div><strong>API:</strong> {API_URL}</div>
          </div>
        }
      >
        <Tag
          icon={<InfoCircleOutlined />}
          color="blue"
          style={{ fontSize: '10px', cursor: 'pointer' }}
          onClick={() => setShowDetails(!showDetails)}
        >
          {version.commit}
        </Tag>
      </Tooltip>
    </div>
  );
}
