/**
 * Test Slack Button Component
 *
 * Button to test Slack integration.
 *
 * Features:
 * - Sends test message to specified channel
 * - Shows detailed result modal
 * - 10-second timeout
 * - Rate limited (5 req/min)
 */

'use client';

import React, { useState } from 'react';
import TestButton from './TestButton';
import TestResultModal from './TestResultModal';
import api from '@/services/api-client';

interface TestSlackButtonProps {
  workspaceId: string;
  channel: string;
  botToken?: string;
  disabled?: boolean;
}

export default function TestSlackButton({
  workspaceId,
  channel,
  botToken,
  disabled = false,
}: TestSlackButtonProps): React.JSX.Element {
  const [resultModalOpen, setResultModalOpen] = useState(false);
  const [testResult, setTestResult] = useState<any>(null);

  const handleTest = async () => {
    // Call real API endpoint
    const response = await api.post('/integrations/test-slack', {
      workspaceId,
      channel,
      botToken, // Include bot token in API request
    });

    return response.data;
  };

  const handleResult = (result: any) => {
    setTestResult(result);
    setResultModalOpen(true);
  };

  return (
    <>
      <TestButton testType="slack" onTest={handleTest} onResult={handleResult} disabled={disabled}>
        Test Slack
      </TestButton>

      <TestResultModal
        open={resultModalOpen}
        onClose={() => setResultModalOpen(false)}
        result={testResult}
        testType="slack"
      />
    </>
  );
}
