/**
 * Admin API Client
 *
 * Handles admin-specific API calls with admin_token authentication.
 *
 * Features:
 * - Uses admin_token (ID token) from localStorage for API auth
 * - Stores admin_refresh_token for silent token renewal
 * - Auto-refreshes tokens 5 minutes before expiry (no MFA required)
 * - Redirects to /admin/login only when refresh token expires (7 days)
 * - Calls /admin/* endpoints
 *
 * Token Lifecycle:
 * - ID/Access tokens: 60 minutes (auto-refreshed silently)
 * - Refresh token: 7 days (requires full re-login with MFA when expired)
 *
 * Security:
 * - Separate token namespace (admin_token vs accessToken)
 * - Separate Cognito user pool (admin vs customer)
 * - Admin-only endpoints
 */

import axios, {
  AxiosInstance,
  AxiosError,
  InternalAxiosRequestConfig,
  AxiosRequestConfig,
} from 'axios';

// API client configuration (same backend, different authentication)
const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

// Refresh token 5 minutes before expiry
const TOKEN_REFRESH_BUFFER_MS = 5 * 60 * 1000;

interface ErrorResponse {
  error: string;
  message: string;
  details?: Record<string, any>;
}

// Admin token management with refresh support
class AdminTokenManager {
  private refreshPromise: Promise<boolean> | null = null;

  getAdminToken(): string | null {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('admin_token');
    }
    return null;
  }

  setAdminToken(token: string): void {
    if (typeof window !== 'undefined') {
      localStorage.setItem('admin_token', token);
    }
  }

  getRefreshToken(): string | null {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('admin_refresh_token');
    }
    return null;
  }

  setRefreshToken(token: string): void {
    if (typeof window !== 'undefined') {
      localStorage.setItem('admin_refresh_token', token);
    }
  }

  clearAllTokens(): void {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('admin_token');
      localStorage.removeItem('admin_refresh_token');
    }
  }

  // Decode JWT to get expiration time
  getTokenExpiry(): number | null {
    const token = this.getAdminToken();
    if (!token) return null;

    try {
      const parts = token.split('.');
      if (parts.length !== 3) return null;

      const payload = JSON.parse(atob(parts[1].replace(/-/g, '+').replace(/_/g, '/')));
      return payload.exp ? payload.exp * 1000 : null; // Convert to milliseconds
    } catch {
      return null;
    }
  }

  // Check if token needs refresh (within buffer time)
  needsRefresh(): boolean {
    const expiry = this.getTokenExpiry();
    if (!expiry) return true;

    return Date.now() >= expiry - TOKEN_REFRESH_BUFFER_MS;
  }

  // Refresh tokens (with deduplication to prevent multiple concurrent refreshes)
  async refreshTokens(): Promise<boolean> {
    // If already refreshing, wait for that to complete
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    const refreshToken = this.getRefreshToken();
    if (!refreshToken) {
      return false;
    }

    this.refreshPromise = this.doRefresh(refreshToken);

    try {
      return await this.refreshPromise;
    } finally {
      this.refreshPromise = null;
    }
  }

  private async doRefresh(refreshToken: string): Promise<boolean> {
    try {
      const response = await axios.post<{
        idToken: string;
        accessToken: string;
        expiresIn: number;
      }>(`${API_BASE_URL}/admin/auth/refresh`, {
        refreshToken,
      });

      // Store new tokens
      this.setAdminToken(response.data.idToken);

      console.log('[AdminTokenManager] Token refreshed successfully');
      return true;
    } catch (error) {
      console.error('[AdminTokenManager] Token refresh failed:', error);
      // Clear tokens on refresh failure - user must re-login
      this.clearAllTokens();
      return false;
    }
  }
}

// Create token manager instance
const adminTokenManager = new AdminTokenManager();

// Create Axios instance for admin API
const adminApiClient: AxiosInstance = axios.create({
  baseURL: `${API_BASE_URL}/v1`,
  timeout: 30000, // 30 seconds
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor: Check token expiry and add admin token to requests
adminApiClient.interceptors.request.use(
  async (config: InternalAxiosRequestConfig) => {
    // Skip token refresh for auth endpoints (login, refresh, challenge, mfa)
    const isAuthEndpoint = config.url?.includes('/admin/auth/');

    // Check if token needs refresh before making request
    if (!isAuthEndpoint && adminTokenManager.needsRefresh()) {
      console.log('[AdminApiClient] Token expiring soon, refreshing...');
      const refreshed = await adminTokenManager.refreshTokens();

      if (!refreshed) {
        // Refresh failed - redirect to login
        if (typeof window !== 'undefined') {
          window.location.href = '/admin/login';
        }
        return Promise.reject(new Error('Session expired'));
      }
    }

    const adminToken = adminTokenManager.getAdminToken();

    if (adminToken) {
      config.headers.Authorization = `Bearer ${adminToken}`;
    }

    // Add request ID for tracing
    config.headers['X-Request-ID'] = crypto.randomUUID();

    return config;
  },
  error => {
    return Promise.reject(error);
  }
);

// Response interceptor: Handle 401 by attempting refresh, then redirect if needed
adminApiClient.interceptors.response.use(
  response => {
    // Success response - return as-is
    return response;
  },
  async (error: AxiosError<ErrorResponse>) => {
    const originalRequest = error.config;

    // Check if error is 401 Unauthorized and not already retried
    if (
      error.response?.status === 401 &&
      originalRequest &&
      !(originalRequest as any)._retry
    ) {
      (originalRequest as any)._retry = true;

      // Skip refresh attempt for auth endpoints
      const isAuthEndpoint = originalRequest.url?.includes('/admin/auth/');

      if (!isAuthEndpoint) {
        // Try to refresh token
        const refreshed = await adminTokenManager.refreshTokens();

        if (refreshed) {
          // Retry original request with new token
          const newToken = adminTokenManager.getAdminToken();
          if (newToken) {
            originalRequest.headers.Authorization = `Bearer ${newToken}`;
          }
          return adminApiClient(originalRequest);
        }
      }

      // Refresh failed or auth endpoint - clear tokens and redirect
      adminTokenManager.clearAllTokens();
      if (typeof window !== 'undefined') {
        window.location.href = '/admin/login';
      }
      return Promise.reject(error);
    }

    // For 4xx errors, pass through the original error so frontend can access response.data.detail
    // This is needed because FastAPI sends validation errors in the 'detail' field
    if (error.response?.status && error.response.status >= 400 && error.response.status < 500) {
      return Promise.reject(error);
    }

    // For 5xx errors, normalize the response
    const normalizedError = {
      status: error.response?.status || 500,
      error: error.response?.data?.error || 'UNKNOWN_ERROR',
      message: error.response?.data?.message || error.message || 'An unexpected error occurred',
      details: error.response?.data?.details || {},
    };

    return Promise.reject(normalizedError);
  }
);

// Export admin API client and token manager
export { adminApiClient, adminTokenManager };

// Convenience methods for admin operations
export const adminApi = {
  // Authentication - NOTE: signIn is handled directly in login page due to MFA challenges
  // This is kept for backwards compatibility but login page handles token storage

  signOut: (): void => {
    adminTokenManager.clearAllTokens();
    if (typeof window !== 'undefined') {
      window.location.href = '/admin/login';
    }
  },

  // Store tokens after successful login (called from login page)
  storeTokens: (idToken: string, refreshToken: string): void => {
    adminTokenManager.setAdminToken(idToken);
    adminTokenManager.setRefreshToken(refreshToken);
  },

  // Generic HTTP methods
  get: <T = unknown>(url: string, config?: AxiosRequestConfig) => adminApiClient.get<T>(url, config),
  post: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    adminApiClient.post<T>(url, data, config),
  put: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    adminApiClient.put<T>(url, data, config),
  patch: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    adminApiClient.patch<T>(url, data, config),
  delete: <T = unknown>(url: string, config?: AxiosRequestConfig) =>
    adminApiClient.delete<T>(url, config),
};

export default adminApi;
