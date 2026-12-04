# Chat Widget (Conca)

React components for the Lassare customer support chatbot (Conca).

## Components

- `ChatWidget.tsx` - Main widget component
- `ChatButton.tsx` - Floating chat button
- `MessageList.tsx` - Message display
- `MessageInput.tsx` - User input field
- `hooks/useChatbot.ts` - API client hook

## Usage

The chat widget is automatically integrated into the Portal layout and appears as a floating button in the bottom-right corner of all pages.

## API

The widget communicates with the chatbot backend at `/api/chatbot/message` using the Portal's Cognito authentication.
