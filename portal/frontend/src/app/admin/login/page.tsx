/**
 * Admin Login Page
 *
 * Server component wrapper that exports metadata for proper browser title.
 * Renders AdminLoginContent client component for the actual login form.
 */

import type { Metadata } from 'next';
import AdminLoginContent from './AdminLoginContent';

export const metadata: Metadata = {
  title: 'Login - Lassare Admin Portal',
  description: 'Sign in to access the Lassare admin backoffice',
};

export default function AdminLoginPage() {
  return <AdminLoginContent />;
}
