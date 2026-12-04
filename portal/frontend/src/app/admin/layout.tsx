/**
 * Admin Layout (Server Component)
 *
 * Sets metadata for all admin pages to prevent the root layout's
 * "Lassare Customer Portal" title from flashing.
 *
 * Forces dynamic rendering since admin pages fetch live data.
 *
 * The AdminLayoutWrapper handles client-side routing logic
 * (conditional wrapping for login vs other pages).
 */

import type { Metadata } from 'next';
import { AdminLayoutWrapper } from './AdminLayoutWrapper';

// Metadata for all admin pages - overrides root layout
export const metadata: Metadata = {
  title: {
    default: 'Lassare Admin Portal',
    template: '%s | Lassare Admin',
  },
  description: 'Lassare internal administration portal',
};

// Force all admin pages to be dynamic (no static generation)
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <AdminLayoutWrapper>{children}</AdminLayoutWrapper>;
}
