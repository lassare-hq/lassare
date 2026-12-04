'use client';

/**
 * Admin Root Page
 *
 * Redirects to /admin/login for unauthenticated users
 * or /admin/dashboard for authenticated admin users.
 */

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function AdminRootPage() {
  const router = useRouter();

  useEffect(() => {
    // Check if admin is already authenticated
    const adminToken = localStorage.getItem('admin_token');

    if (adminToken) {
      // Validate token format quickly
      const tokenParts = adminToken.split('.');
      if (tokenParts.length === 3) {
        try {
          const payload = JSON.parse(atob(tokenParts[1].replace(/-/g, '+').replace(/_/g, '/')));
          const now = Math.floor(Date.now() / 1000);

          // If token not expired, redirect to dashboard
          if (payload.exp && payload.exp > now) {
            router.push('/admin/dashboard');
            return;
          }
        } catch {
          // Invalid token, clear it
          localStorage.removeItem('admin_token');
        }
      }
    }

    // Not authenticated or token invalid, redirect to login
    router.push('/admin/login');
  }, [router]);

  // Show nothing while redirecting
  return null;
}
