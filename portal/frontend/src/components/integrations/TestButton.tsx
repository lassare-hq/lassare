/**
 * Test Button Component
 *
 * Shared button component for integration tests with:
 * - Loading spinner (10-second timeout)
 * - ARIA live region for screen readers
 * - Success/error states
 * - Accessible labels
 *
 * Features:
 * - 10-second timeout matching backend
 * - ARIA live region announces results
 * - Visible focus indicators
 */

'use client';

import React, { useState } from 'react';
import { Button, message } from 'antd';
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  LoadingOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

interface TestButtonProps {
  testType: 'slack' | 'email' | 'webhook';
  onTest: () => Promise<{ success: boolean; message: string; details?: any }>;
  onResult?: (result: any) => void;
  disabled?: boolean;
  children?: React.ReactNode;
}

export default function TestButton({
  testType,
  onTest,
  onResult,
  disabled = false,
  children,
}: TestButtonProps): React.JSX.Element {
  const [testing, setTesting] = useState(false);
  const [testStatus, setTestStatus] = useState<'idle' | 'success' | 'error'>('idle');
  const [liveMessage, setLiveMessage] = useState<string>('');

  const handleTest = async () => {
    setTesting(true);
    setTestStatus('idle');
    setLiveMessage(`Testing ${testType} integration...`);

    try {
      // 10-second timeout
      const timeoutPromise = new Promise<never>((_, reject) =>
        setTimeout(() => reject(new Error('Test timed out after 10 seconds')), 10000)
      );

      const result = await Promise.race([onTest(), timeoutPromise]);

      if (result.success) {
        setTestStatus('success');
        setLiveMessage(`${testType} test successful: ${result.message}`);
        message.success(result.message);
      } else {
        setTestStatus('error');
        setLiveMessage(`${testType} test failed: ${result.message}`);
        message.error(result.message);
      }

      // Call result handler to show detailed modal
      onResult?.(result);
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Test failed unexpectedly';
      setTestStatus('error');
      setLiveMessage(`${testType} test error: ${errorMessage}`);
      message.error(errorMessage);

      onResult?.({
        success: false,
        message: errorMessage,
        error: 'client_error',
      });
    } finally {
      setTesting(false);
    }
  };

  // Button icon based on status
  const getIcon = () => {
    if (testing) return <LoadingOutlined />;
    if (testStatus === 'success') return <CheckCircleOutlined />;
    if (testStatus === 'error') return <CloseCircleOutlined />;
    return <ThunderboltOutlined />;
  };

  // Button type based on status
  const getButtonType = (): 'primary' | 'default' | 'dashed' | 'link' | 'text' => {
    if (testStatus === 'success') return 'default';
    if (testStatus === 'error') return 'default';
    return 'primary';
  };

  return (
    <>
      {/* ARIA live region for screen readers */}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        style={{
          position: 'absolute',
          left: '-10000px',
          width: '1px',
          height: '1px',
          overflow: 'hidden',
        }}
      >
        {liveMessage}
      </div>

      <Button
        type={getButtonType()}
        icon={getIcon()}
        onClick={handleTest}
        loading={testing}
        disabled={disabled || testing}
        danger={testStatus === 'error'}
        style={{
          borderColor:
            testStatus === 'success' ? '#52c41a' : testStatus === 'error' ? '#ff4d4f' : undefined,
          color:
            testStatus === 'success' ? '#52c41a' : testStatus === 'error' ? '#ff4d4f' : undefined,
        }}
        aria-label={`Test ${testType} integration${testing ? ' - Testing in progress' : ''}`}
      >
        {testing
          ? 'Testing...'
          : testStatus === 'success'
            ? 'Test Successful'
            : testStatus === 'error'
              ? 'Test Failed'
              : children || 'Test Integration'}
      </Button>
    </>
  );
}
