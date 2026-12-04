/**
 * Environment constants and URL utilities
 *
 * Derives environment and URLs from NEXT_PUBLIC_API_URL pattern:
 * - portal-api-dev.lassare.com -> dev environment
 * - portal-api.lassare.com -> prod environment
 */

// API URL from environment
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// Environment detection from API URL
export const IS_DEV = API_URL.includes('-dev');
export const IS_STAGING = API_URL.includes('-staging');
export const IS_PROD = !IS_DEV && !IS_STAGING && !API_URL.includes('localhost');

// Set true to replace the signup form with a "coming back soon" card.
export const SIGNUP_PAUSED = false;

// Website base URL (marketing site)
// Derived from environment: dev -> www-dev.lassare.com, prod -> lassare.com
export const WEBSITE_BASE_URL = IS_DEV
  ? 'https://www-dev.lassare.com'
  : IS_STAGING
    ? 'https://www-staging.lassare.com'
    : 'https://lassare.com';

// Legal document URLs
export const LEGAL_URLS = {
  terms: `${WEBSITE_BASE_URL}/en/terms`,
  privacy: `${WEBSITE_BASE_URL}/en/privacy`,
  dpa: `${WEBSITE_BASE_URL}/en/dpa`,
} as const;

// Documentation URL
export const DOCS_URL = 'https://docs.lassare.com';

// Slack install URL is now fetched dynamically from the backend
// via GET /companies/{id}/slack/install-url (HMAC-signed state for OAuth callback)
