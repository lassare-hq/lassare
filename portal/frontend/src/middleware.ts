import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

/**
 * Domain-based routing middleware
 *
 * Separates admin portal (admin-dev.lassare.com) from customer portal (portal-dev.lassare.com)
 * by routing requests based on hostname.
 */
export function middleware(request: NextRequest) {
  const hostname = request.headers.get('host') || '';
  const pathname = request.nextUrl.pathname;

  // Admin domain (admin-dev.lassare.com or admin.lassare.com)
  const isAdminDomain = hostname.startsWith('admin-') || hostname === 'admin.lassare.com';

  // Customer domain (portal-dev.lassare.com or portal.lassare.com)
  const isCustomerDomain = hostname.startsWith('portal-') || hostname === 'portal.lassare.com';

  // --- Admin Portal Rules ---
  if (isAdminDomain) {
    // Allow admin routes
    if (pathname.startsWith('/admin')) {
      return NextResponse.next();
    }

    // Redirect root to admin login
    if (pathname === '/') {
      return NextResponse.redirect(new URL('/admin/login', request.url));
    }

    // Block customer routes on admin domain
    if (
      pathname.startsWith('/auth') ||
      pathname.startsWith('/dashboard') ||
      pathname.startsWith('/projects') ||
      pathname.startsWith('/api-keys') ||
      pathname.startsWith('/webhooks') ||
      pathname.startsWith('/team') ||
      pathname.startsWith('/settings') ||
      pathname.startsWith('/usage') ||
      pathname.startsWith('/analytics') ||
      pathname.startsWith('/requests')
    ) {
      // Redirect to admin login with message
      return NextResponse.redirect(new URL('/admin/login?error=customer_route', request.url));
    }
  }

  // --- Customer Portal Rules ---
  if (isCustomerDomain) {
    // Allow customer routes
    if (
      pathname.startsWith('/auth') ||
      pathname.startsWith('/dashboard') ||
      pathname.startsWith('/projects') ||
      pathname.startsWith('/api-keys') ||
      pathname.startsWith('/webhooks') ||
      pathname.startsWith('/team') ||
      pathname.startsWith('/settings') ||
      pathname.startsWith('/usage') ||
      pathname.startsWith('/analytics') ||
      pathname.startsWith('/requests') ||
      pathname === '/'
    ) {
      return NextResponse.next();
    }

    // Block admin routes on customer domain
    if (pathname.startsWith('/admin')) {
      // Redirect to customer signin
      return NextResponse.redirect(new URL('/auth/signin?error=admin_route', request.url));
    }
  }

  // Allow everything else (local development, etc.)
  return NextResponse.next();
}

// Only run middleware on specific paths
export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     * - public assets
     */
    '/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)',
  ],
};
