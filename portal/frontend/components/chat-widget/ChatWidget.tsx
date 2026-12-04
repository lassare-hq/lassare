/**
 * ChatWidget component for customer support chatbot.
 *
 * Main component that composes ChatButton, MessageList, and MessageInput.
 * Manages widget state (open/closed) and integrates useChatbot hook.
 * Includes error handling with retry button and FAQ link display.
 */

'use client';

import React, { useState } from 'react';
import { ChatButton } from './ChatButton';
import { MessageList } from './MessageList';
import { MessageInput } from './MessageInput';
import { useChatbot } from './hooks/useChatbot';

interface ChatWidgetProps {
  apiBaseUrl?: string;
}

export const ChatWidget: React.FC<ChatWidgetProps> = ({ apiBaseUrl }) => {
  const [isOpen, setIsOpen] = useState(false);
  const {
    messages,
    isLoading,
    error,
    retryAfter,
    faqLink,
    sendMessage,
    clearError,
    reset,
    escalate,
    submitFeedback,
  } = useChatbot({ apiBaseUrl });

  const handleToggle = () => {
    setIsOpen(prev => !prev);
  };

  const handleSend = async (message: string) => {
    await sendMessage(message);
  };

  const handleRetry = () => {
    clearError();
  };

  const handleReset = () => {
    if (window.confirm('Are you sure you want to reset this conversation?')) {
      reset();
    }
  };

  const handleEscalate = () => {
    if (
      window.confirm(
        'Escalate this conversation to human support? A specialist will follow up with you shortly.'
      )
    ) {
      const reason = window.prompt('Optional: Briefly describe why you need human assistance');
      escalate(reason || undefined);
    }
  };

  const handleFeedback = async (messageId: string, rating: number, comment?: string) => {
    await submitFeedback(rating, comment, messageId);
  };

  return (
    <>
      {/* Floating chat button */}
      <ChatButton isOpen={isOpen} onClick={handleToggle} />

      {/* Chat widget panel */}
      {isOpen && (
        <div className="fixed bottom-24 right-6 z-50 flex h-[600px] w-[400px] flex-col overflow-hidden rounded-lg bg-white shadow-2xl">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-gray-200 bg-blue-600 px-4 py-3 text-white">
            <div className="flex items-center space-x-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-blue-500">
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  className="h-5 w-5"
                  viewBox="0 0 20 20"
                  fill="currentColor"
                >
                  <path
                    fillRule="evenodd"
                    d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-6-3a2 2 0 11-4 0 2 2 0 014 0zm-2 4a5 5 0 00-4.546 2.916A5.986 5.986 0 0010 16a5.986 5.986 0 004.546-2.084A5 5 0 0010 11z"
                    clipRule="evenodd"
                  />
                </svg>
              </div>
              <div>
                <p className="text-sm font-medium">Conca</p>
                <p className="text-xs text-blue-100">Lassare Support</p>
              </div>
            </div>
            <div className="flex items-center space-x-1">
              {/* Escalate button */}
              <button
                onClick={handleEscalate}
                className="rounded p-1 hover:bg-blue-700"
                aria-label="Escalate to human support"
                title="Talk to a human specialist"
                type="button"
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  className="h-5 w-5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M18 9v3m0 0v3m0-3h3m-3 0h-3m-2-5a4 4 0 11-8 0 4 4 0 018 0zM3 20a6 6 0 0112 0v1H3v-1z"
                  />
                </svg>
              </button>

              {/* View History button */}
              <button
                onClick={() => {
                  // Future: Navigate to conversation history page
                  window.alert('Conversation history feature coming soon!');
                }}
                className="rounded p-1 hover:bg-blue-700"
                aria-label="View conversation history"
                title="View past conversations"
                type="button"
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  className="h-5 w-5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"
                  />
                </svg>
              </button>

              {/* Reset conversation button */}
              <button
                onClick={handleReset}
                className="rounded p-1 hover:bg-blue-700"
                aria-label="Reset conversation"
                title="Reset conversation"
                type="button"
              >
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  className="h-5 w-5"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"
                  />
                </svg>
              </button>
            </div>
          </div>

          {/* Error banner */}
          {error && (
            <div className="border-b border-red-200 bg-red-50 px-4 py-3">
              <div className="flex items-start justify-between">
                <div className="flex-1">
                  <p className="text-sm font-medium text-red-800">Error</p>
                  <p className="mt-1 text-sm text-red-700">{error}</p>

                  {/* Retry info */}
                  {retryAfter && (
                    <p className="mt-1 text-xs text-red-600">
                      Please retry in {retryAfter} seconds
                    </p>
                  )}

                  {/* FAQ link */}
                  {faqLink && (
                    <a
                      href={faqLink}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-2 inline-block text-xs font-medium text-red-600 underline hover:text-red-800"
                    >
                      View FAQ for help →
                    </a>
                  )}
                </div>

                {/* Retry and close buttons */}
                <div className="ml-3 flex space-x-2">
                  <button
                    onClick={handleRetry}
                    className="rounded bg-red-100 px-3 py-1 text-xs font-medium text-red-800 hover:bg-red-200"
                    type="button"
                  >
                    Retry
                  </button>
                  <button
                    onClick={clearError}
                    className="rounded p-1 text-red-600 hover:bg-red-100"
                    aria-label="Dismiss error"
                    type="button"
                  >
                    <svg
                      xmlns="http://www.w3.org/2000/svg"
                      className="h-4 w-4"
                      fill="none"
                      viewBox="0 0 24 24"
                      stroke="currentColor"
                      strokeWidth={2}
                    >
                      <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                    </svg>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Message list */}
          <MessageList
            messages={messages}
            isLoading={isLoading}
            onSubmitFeedback={handleFeedback}
          />

          {/* Input area */}
          <MessageInput
            onSend={handleSend}
            disabled={isLoading}
            placeholder="Ask about Lassare workflows, integrations..."
          />
        </div>
      )}
    </>
  );
};
