/**
 * Test Email Button Component
 *
 * Button to test email integration.
 *
 * Features:
 * - Sends test email to specified address
 * - Shows detailed result modal
 * - 10-second timeout
 * - Rate limited (3 req/min)
 */

'use client';

import React, { useState } from 'react';
import TestButton from './TestButton';
import TestResultModal from './TestResultModal';
import api from '@/services/api-client';

interface TestEmailButtonProps {
  recipientEmail: string;
  // companyName reserved for future API integration
  disabled?: boolean;
}

export default function TestEmailButton({
  recipientEmail,
  disabled = false,
}: TestEmailButtonProps): React.JSX.Element {
  const [resultModalOpen, setResultModalOpen] = useState(false);
  const [testResult, setTestResult] = useState<any>(null);

  const handleTest = async () => {
    // Call real API endpoint
    const response = await api.post('/integrations/test-email', {
      recipientEmail,
    });

    return response.data;
  };

  const handleResult = (result: any) => {
    setTestResult(result);
    setResultModalOpen(true);
  };

  return (
    <>
      <TestButton testType="email" onTest={handleTest} onResult={handleResult} disabled={disabled}>
        Test Email
      </TestButton>

      <TestResultModal
        open={resultModalOpen}
        onClose={() => setResultModalOpen(false)}
        result={testResult}
        testType="email"
      />
    </>
  );
}
