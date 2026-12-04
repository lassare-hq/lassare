/**
 * Test Webhook Button Component
 *
 * Button to test webhook integration.
 *
 * Features:
 * - Sends test payload with HMAC signature
 * - Shows detailed result modal
 * - 10-second timeout
 * - Rate limited (10 req/min)
 */

'use client';

import React, { useState } from 'react';
import TestButton from './TestButton';
import TestResultModal from './TestResultModal';
import api from '@/services/api-client';

interface TestWebhookButtonProps {
  webhookUrl: string;
  webhookSecret: string;
  disabled?: boolean;
}

export default function TestWebhookButton({
  webhookUrl,
  webhookSecret,
  disabled = false,
}: TestWebhookButtonProps): React.JSX.Element {
  const [resultModalOpen, setResultModalOpen] = useState(false);
  const [testResult, setTestResult] = useState<any>(null);

  const handleTest = async () => {
    // Call real API endpoint
    const response = await api.post('/integrations/test-webhook', {
      webhookUrl,
      webhookSecret,
    });

    return response.data;
  };

  const handleResult = (result: any) => {
    setTestResult(result);
    setResultModalOpen(true);
  };

  return (
    <>
      <TestButton
        testType="webhook"
        onTest={handleTest}
        onResult={handleResult}
        disabled={disabled}
      >
        Test Webhook
      </TestButton>

      <TestResultModal
        open={resultModalOpen}
        onClose={() => setResultModalOpen(false)}
        result={testResult}
        testType="webhook"
      />
    </>
  );
}
