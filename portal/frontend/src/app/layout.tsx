/**
 * Root Layout
 *
 * Wraps the entire application with:
 * - Ant Design ConfigProvider (theme)
 * - AuthProvider (authentication context)
 * - Global styles
 *
 * Note: ChatWidget (Feature 003) not yet implemented - commented out
 */

import React from 'react';
import type { Metadata } from 'next';
import { ConfigProvider, App } from 'antd';
import { AuthProvider } from '@/contexts/AuthContext';
import VersionDisplay from '@/components/VersionDisplay';
// import { ChatWidget } from '@/components/chat-widget/ChatWidget';  // TODO: Uncomment when Feature 003 implemented
import { theme } from '@/styles/theme';
import './globals.css';

const CDN_BASE = process.env.NEXT_PUBLIC_CDN_BASE_URL || 'https://assets-dev.lassare.com';

export const metadata: Metadata = {
  title: 'Lassare Customer Portal',
  description: 'Manage your Lassare API integrations',
  icons: {
    icon: [
      { url: `${CDN_BASE}/icons/lassare-icon-red-32x32.png`, sizes: '32x32', type: 'image/png' },
      { url: `${CDN_BASE}/icons/lassare-icon-red.svg`, type: 'image/svg+xml' },
    ],
    shortcut: `${CDN_BASE}/icons/favicon.ico`,
    apple: `${CDN_BASE}/icons/apple-touch-icon.png`,
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }): React.JSX.Element {
  return (
    <html lang="en">
      <head>
        {/* Safari pinned tab icon */}
        <link rel="mask-icon" href={`${CDN_BASE}/icons/safari-pinned-tab.svg`} color="#D64025" />
        {/* Theme color for mobile browsers */}
        <meta name="theme-color" content="#D64025" />
      </head>
      <body>
        <ConfigProvider theme={theme}>
          <App>
            <AuthProvider>
              {children}
              {/* Only show version info on dev/staging for debugging */}
              {(process.env.NEXT_PUBLIC_API_URL?.includes('-dev') || process.env.NEXT_PUBLIC_API_URL?.includes('-staging')) && (
                <VersionDisplay />
              )}
              {/* <ChatWidget /> */} {/* TODO: Uncomment when Feature 003 implemented */}
            </AuthProvider>
          </App>
        </ConfigProvider>
      </body>
    </html>
  );
}
