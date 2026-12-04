/**
 * useChatbot hook for customer support chatbot.
 *
 * Manages chatbot state, API calls, and error handling.
 * Integrates with Cognito authentication and backend API.
 */

'use client';

import { useState, useCallback } from 'react';
import { Message } from '../MessageList';

interface SendMessageResponse {
  success: boolean;
  message?: string;
  conversation_id: string;
  message_id: string;
  response: string;
  escalated: boolean;
  sources: Array<{
    title: string;
    url: string;
    type: string;
  }>;
  metadata: {
    error?: string;
    retry_after?: number;
    confidence?: number;
    tokens?: {
      input: number;
      output: number;
    };
    cost?: number;
  };
}

interface UseChatbotOptions {
  apiBaseUrl?: string;
}

interface UseChatbotReturn {
  messages: Message[];
  isLoading: boolean;
  error: string | null;
  retryAfter: number | null;
  faqLink: string | null;
  sendMessage: (content: string) => Promise<void>;
  clearError: () => void;
  reset: () => void;
  escalate: (reason?: string) => Promise<void>;
  submitFeedback: (rating: number, comment?: string, messageId?: string) => Promise<void>;
}

export const useChatbot = (options: UseChatbotOptions = {}): UseChatbotReturn => {
  const { apiBaseUrl = '/api/chatbot' } = options;

  const [messages, setMessages] = useState<Message[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryAfter, setRetryAfter] = useState<number | null>(null);
  const [faqLink, setFaqLink] = useState<string | null>(null);

  const clearError = useCallback(() => {
    setError(null);
    setRetryAfter(null);
    setFaqLink(null);
  }, []);

  const reset = useCallback(() => {
    setMessages([]);
    setConversationId(null);
    setIsLoading(false);
    clearError();
  }, [clearError]);

  const sendMessage = useCallback(
    async (content: string) => {
      // Clear previous errors
      clearError();

      // Add user message to UI
      const userMessage: Message = {
        id: `user-${Date.now()}`,
        role: 'user',
        content,
        timestamp: new Date().toISOString(),
      };
      setMessages(prev => [...prev, userMessage]);
      setIsLoading(true);

      try {
        // Call backend API
        const response = await fetch(`${apiBaseUrl}/message`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          credentials: 'include', // Include cookies for auth
          body: JSON.stringify({
            message: content,
            conversation_id: conversationId,
          }),
        });

        if (!response.ok) {
          // HTTP error
          const errorData = await response.json().catch(() => ({}));

          // Handle rate limiting
          if (response.status === 429) {
            const retryAfter = parseInt(response.headers.get('Retry-After') || '3600', 10);
            setRetryAfter(retryAfter);
            throw new Error(
              errorData.detail ||
                `Rate limit exceeded. Please try again in ${Math.ceil(retryAfter / 60)} minutes.`
            );
          }

          throw new Error(errorData.detail || `HTTP ${response.status}: ${response.statusText}`);
        }

        const data: SendMessageResponse = await response.json();

        // Handle API error response (success: false)
        if (!data.success) {
          setError(data.message || 'An error occurred');
          if (data.metadata.retry_after) {
            setRetryAfter(data.metadata.retry_after);
          }
          if (data.metadata.error === 'anthropic_api_unavailable') {
            setFaqLink('https://docs.lassare.com/faq#api-errors');
          }
          return;
        }

        // Update conversation ID
        if (!conversationId && data.conversation_id) {
          setConversationId(data.conversation_id);
        }

        // Add bot response to UI
        const botMessage: Message = {
          id: data.message_id,
          role: 'assistant',
          content: data.response,
          timestamp: new Date().toISOString(),
          sources: data.sources,
          escalated: data.escalated,
        };
        setMessages(prev => [...prev, botMessage]);
      } catch (err) {
        // Network or unexpected error
        const errorMessage = err instanceof Error ? err.message : 'Failed to send message';
        setError(errorMessage);
        setFaqLink('https://docs.lassare.com/faq#api-errors');
      } finally {
        setIsLoading(false);
      }
    },
    [apiBaseUrl, conversationId, clearError]
  );

  const escalate = useCallback(
    async (reason?: string) => {
      if (!conversationId) {
        setError('No active conversation to escalate');
        return;
      }

      try {
        const response = await fetch(`${apiBaseUrl}/conversations/${conversationId}/escalate`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          credentials: 'include',
          body: JSON.stringify({ reason: reason || undefined }),
        });

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        // Success - show confirmation message
        clearError();
      } catch (err) {
        const errorMessage = err instanceof Error ? err.message : 'Failed to escalate conversation';
        setError(errorMessage);
      }
    },
    [apiBaseUrl, conversationId, clearError]
  );

  const submitFeedback = useCallback(
    async (rating: number, comment?: string, messageId?: string) => {
      if (!conversationId) {
        setError('No active conversation to rate');
        return;
      }

      try {
        const response = await fetch(`${apiBaseUrl}/conversations/${conversationId}/feedback`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          credentials: 'include',
          body: JSON.stringify({ rating, comment: comment || undefined }),
        });

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        // Success - update messages with feedback
        if (messageId) {
          setMessages(prev =>
            prev.map(msg =>
              msg.id === messageId ? { ...msg, feedback: { rating, comment } } : msg
            )
          );
        }
        clearError();
      } catch (err) {
        const errorMessage = err instanceof Error ? err.message : 'Failed to submit feedback';
        setError(errorMessage);
      }
    },
    [apiBaseUrl, conversationId, clearError]
  );

  return {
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
  };
};
