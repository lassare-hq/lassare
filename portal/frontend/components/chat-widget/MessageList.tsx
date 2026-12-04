/**
 * MessageList component for the customer support chatbot.
 *
 * Displays conversation messages with user/bot styling and source citations.
 * Auto-scrolls to bottom when new messages arrive.
 * Includes 5-star feedback UI for bot responses.
 */

'use client';

import React, { useEffect, useRef, useState } from 'react';

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
  sources?: Array<{
    title: string;
    url: string;
    type: string;
  }>;
  escalated?: boolean;
  feedback?: {
    rating: number;
    comment?: string;
  };
}

interface MessageListProps {
  messages: Message[];
  isLoading?: boolean;
  onSubmitFeedback?: (messageId: string, rating: number, comment?: string) => Promise<void>;
}

/**
 * FeedbackRating component for bot message feedback.
 */
interface FeedbackRatingProps {
  messageId: string;
  existingFeedback?: { rating: number; comment?: string };
  onSubmit: (messageId: string, rating: number, comment?: string) => Promise<void>;
}

const FeedbackRating: React.FC<FeedbackRatingProps> = ({
  messageId,
  existingFeedback,
  onSubmit,
}) => {
  const [hoveredRating, setHoveredRating] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [showSuccess, setShowSuccess] = useState(false);

  const handleRatingClick = async (rating: number) => {
    if (existingFeedback || submitting) return;

    setSubmitting(true);
    try {
      await onSubmit(messageId, rating);
      setShowSuccess(true);
      setTimeout(() => setShowSuccess(false), 3000);
    } catch (error) {
      console.error('Failed to submit feedback:', error);
    } finally {
      setSubmitting(false);
    }
  };

  // If feedback already submitted, show confirmation
  if (existingFeedback) {
    return (
      <div className="mt-2 border-t border-gray-300 pt-2">
        <div className="flex items-center space-x-1 text-xs text-gray-600">
          <span>Your feedback:</span>
          {[1, 2, 3, 4, 5].map(star => (
            <svg
              key={star}
              xmlns="http://www.w3.org/2000/svg"
              className={`h-4 w-4 ${
                star <= existingFeedback.rating
                  ? 'fill-yellow-400 text-yellow-400'
                  : 'fill-gray-300 text-gray-300'
              }`}
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M11.48 3.499a.562.562 0 011.04 0l2.125 5.111a.563.563 0 00.475.345l5.518.442c.499.04.701.663.321.988l-4.204 3.602a.563.563 0 00-.182.557l1.285 5.385a.562.562 0 01-.84.61l-4.725-2.885a.563.563 0 00-.586 0L6.982 20.54a.562.562 0 01-.84-.61l1.285-5.386a.562.562 0 00-.182-.557l-4.204-3.602a.563.563 0 01.321-.988l5.518-.442a.563.563 0 00.475-.345L11.48 3.5z"
              />
            </svg>
          ))}
          <span className="ml-1 text-green-600">✓ Thank you!</span>
        </div>
      </div>
    );
  }

  // Show success message temporarily
  if (showSuccess) {
    return (
      <div className="mt-2 border-t border-gray-300 pt-2">
        <div className="text-xs text-green-600">✓ Feedback submitted. Thank you!</div>
      </div>
    );
  }

  // Show rating UI
  return (
    <div className="mt-2 border-t border-gray-300 pt-2">
      <div className="flex items-center space-x-1">
        <span className="text-xs text-gray-600">Rate this response:</span>
        {[1, 2, 3, 4, 5].map(star => (
          <button
            key={star}
            onClick={() => handleRatingClick(star)}
            onMouseEnter={() => setHoveredRating(star)}
            onMouseLeave={() => setHoveredRating(null)}
            disabled={submitting}
            className="transition-transform hover:scale-110 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label={`Rate ${star} stars`}
            type="button"
          >
            <svg
              xmlns="http://www.w3.org/2000/svg"
              className={`h-5 w-5 ${
                (hoveredRating !== null && star <= hoveredRating) || submitting
                  ? 'fill-yellow-400 text-yellow-400'
                  : 'fill-gray-300 text-gray-300'
              }`}
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1}
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M11.48 3.499a.562.562 0 011.04 0l2.125 5.111a.563.563 0 00.475.345l5.518.442c.499.04.701.663.321.988l-4.204 3.602a.563.563 0 00-.182.557l1.285 5.385a.562.562 0 01-.84.61l-4.725-2.885a.563.563 0 00-.586 0L6.982 20.54a.562.562 0 01-.84-.61l1.285-5.386a.562.562 0 00-.182-.557l-4.204-3.602a.563.563 0 01.321-.988l5.518-.442a.563.563 0 00.475-.345L11.48 3.5z"
              />
            </svg>
          </button>
        ))}
      </div>
    </div>
  );
};

export const MessageList: React.FC<MessageListProps> = ({
  messages,
  isLoading = false,
  onSubmitFeedback,
}) => {
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom when messages change
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  const formatTime = (timestamp: string): string => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', {
      hour: 'numeric',
      minute: '2-digit',
    });
  };

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      {/* Conversation history indicator */}
      {messages.length > 5 && (
        <div className="border-b border-gray-200 bg-gray-50 px-4 py-2">
          <div className="flex items-center justify-between text-xs text-gray-600">
            <span>{messages.length} messages in conversation</span>
            <button
              onClick={() => messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })}
              className="text-blue-600 hover:text-blue-800 hover:underline"
              type="button"
            >
              Jump to latest
            </button>
          </div>
        </div>
      )}

      {/* Messages area */}
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {messages.length === 0 && !isLoading && (
          <div className="flex h-full items-center justify-center text-center text-gray-500">
            <div>
              <p className="text-lg font-medium">Welcome to Lassare Support</p>
              <p className="mt-2 text-sm">
                Ask me anything about Lassare approval workflows, integrations, or troubleshooting.
              </p>
            </div>
          </div>
        )}

        {messages.map(message => (
          <div
            key={message.id}
            className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            <div
              className={`max-w-[80%] rounded-lg px-4 py-2 ${
                message.role === 'user' ? 'bg-blue-600 text-white' : 'bg-gray-100 text-gray-900'
              }`}
            >
              {/* Message content */}
              <div className="whitespace-pre-wrap break-words text-sm">{message.content}</div>

              {/* Escalation notice */}
              {message.escalated && (
                <div className="mt-2 border-t border-gray-300 pt-2 text-xs italic text-gray-600">
                  ⚠️ Escalated to support team
                </div>
              )}

              {/* Sources */}
              {message.sources && message.sources.length > 0 && (
                <div className="mt-2 border-t border-gray-300 pt-2">
                  <p className="text-xs font-medium text-gray-600">Sources:</p>
                  <ul className="mt-1 space-y-1">
                    {message.sources.map((source, idx) => (
                      <li key={idx}>
                        <a
                          href={source.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-xs text-blue-600 hover:underline"
                        >
                          {source.title} ({source.type})
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Timestamp */}
              <div
                className={`mt-1 text-xs ${
                  message.role === 'user' ? 'text-blue-200' : 'text-gray-500'
                }`}
              >
                {formatTime(message.timestamp)}
              </div>

              {/* Feedback UI (only for bot messages) */}
              {message.role === 'assistant' && onSubmitFeedback && (
                <FeedbackRating
                  messageId={message.id}
                  existingFeedback={message.feedback}
                  onSubmit={onSubmitFeedback}
                />
              )}
            </div>
          </div>
        ))}

        {/* Loading indicator */}
        {isLoading && (
          <div className="flex justify-start">
            <div className="max-w-[80%] rounded-lg bg-gray-100 px-4 py-2">
              <div className="flex space-x-2">
                <div className="h-2 w-2 animate-bounce rounded-full bg-gray-400"></div>
                <div
                  className="h-2 w-2 animate-bounce rounded-full bg-gray-400"
                  style={{ animationDelay: '0.2s' }}
                ></div>
                <div
                  className="h-2 w-2 animate-bounce rounded-full bg-gray-400"
                  style={{ animationDelay: '0.4s' }}
                ></div>
              </div>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>
    </div>
  );
};
