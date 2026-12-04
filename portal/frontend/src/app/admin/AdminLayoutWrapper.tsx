'use client';

/**
 * Admin Layout Wrapper (Client Component)
 *
 * Client-side logic for admin layout:
 * - Conditional wrapping based on pathname (login vs other pages)
 * - Dynamic title updates for specific pages
 *
 * Note: Base title is set via metadata in layout.tsx (server component).
 * This component only handles client-side routing logic.
 */

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { AdminLayout as AdminLayoutComponent } from '@/components/admin/AdminLayout';

export function AdminLayoutWrapper({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  // Update title for login page (other pages use default from metadata)
  useEffect(() => {
    if (pathname === '/admin/login') {
      document.title = 'Login - Lassare Admin Portal';
    }
    // Note: Don't reset title for other pages - let Next.js metadata handle it
  }, [pathname]);

  // Don't wrap login page with AdminLayout (it has its own layout)
  if (pathname === '/admin/login') {
    return <>{children}</>;
  }

  // Wrap all other admin pages with AdminLayout (navigation + sidebar)
  return <AdminLayoutComponent>{children}</AdminLayoutComponent>;
}
