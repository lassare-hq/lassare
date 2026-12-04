/**
 * Home Page (Root /)
 *
 * Redirects authenticated users to /dashboard (or /ask/dashboard in ASK_ONLY_MODE)
 * Redirects unauthenticated users to /auth/signin
 */

'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/contexts/AuthContext';

export default function HomePage(): React.JSX.Element | null {
  const router = useRouter();
  const { isAuthenticated, isLoading } = useAuth();

  // Feature 007: ASK_ONLY_MODE redirects to /ask/dashboard
  const isAskOnlyMode = process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true';
  const dashboardPath = isAskOnlyMode ? '/ask/dashboard' : '/dashboard';

  useEffect(() => {
    if (!isLoading) {
      if (isAuthenticated) {
        router.push(dashboardPath);
      } else {
        router.push('/auth/signin');
      }
    }
  }, [isLoading, isAuthenticated, router, dashboardPath]);

  return null;
}
