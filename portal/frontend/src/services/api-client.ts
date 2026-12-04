/**
 * API Client with Axios Interceptor for Token Refresh
 *
 * Handles:
 * - Automatic access token refresh
 * - Request/response interceptors
 * - Error normalization
 * - Retry logic for 401 errors
 *
 * Token Refresh Flow:
 * 1. Request fails with 401 Unauthorized
 * 2. Interceptor catches error
 * 3. Calls /auth/refresh with refresh token
 * 4. Updates access token in memory
 * 5. Retries original request
 * 6. If refresh fails (401), redirects to login
 */

import axios, {
  AxiosInstance,
  AxiosError,
  InternalAxiosRequestConfig,
  AxiosRequestConfig,
} from 'axios';

// API client configuration
const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface TokenResponse {
  accessToken: string;
  cognitoAccessToken: string;  // For MFA operations
  refreshToken: string;
  expiresIn: number;
}

interface ErrorResponse {
  error: string;
  message: string;
  details?: Record<string, any>;
}

// Token management (in-memory storage)
class TokenManager {
  private accessToken: string | null = null;
  private cognitoAccessToken: string | null = null;  // For MFA operations
  private refreshToken: string | null = null;
  private isRefreshing = false;
  private refreshPromise: Promise<string> | null = null;

  setTokens(accessToken: string, refreshToken: string, cognitoAccessToken?: string): void {
    this.accessToken = accessToken;
    this.refreshToken = refreshToken;
    if (cognitoAccessToken) {
      this.cognitoAccessToken = cognitoAccessToken;
    }

    // Store tokens in localStorage for persistence across page navigation
    // Note: In production, consider using httpOnly cookies for better security
    if (typeof window !== 'undefined') {
      localStorage.setItem('accessToken', accessToken);
      localStorage.setItem('refreshToken', refreshToken);
      if (cognitoAccessToken) {
        localStorage.setItem('cognitoAccessToken', cognitoAccessToken);
      }
    }
  }

  getAccessToken(): string | null {
    // Try memory first, then localStorage (for page refreshes/navigation)
    if (this.accessToken) {
      return this.accessToken;
    }

    if (typeof window !== 'undefined') {
      const token = localStorage.getItem('accessToken');
      if (token) {
        this.accessToken = token; // Restore to memory
        return token;
      }
    }

    return null;
  }

  getRefreshToken(): string | null {
    // Try memory first, then localStorage
    if (this.refreshToken) {
      return this.refreshToken;
    }

    if (typeof window !== 'undefined') {
      return localStorage.getItem('refreshToken');
    }

    return null;
  }

  getCognitoAccessToken(): string | null {
    // Try memory first, then localStorage
    if (this.cognitoAccessToken) {
      return this.cognitoAccessToken;
    }

    if (typeof window !== 'undefined') {
      const token = localStorage.getItem('cognitoAccessToken');
      if (token) {
        this.cognitoAccessToken = token;
        return token;
      }
    }

    return null;
  }

  clearTokens(): void {
    this.accessToken = null;
    this.cognitoAccessToken = null;
    this.refreshToken = null;

    if (typeof window !== 'undefined') {
      localStorage.removeItem('accessToken');
      localStorage.removeItem('cognitoAccessToken');
      localStorage.removeItem('refreshToken');
    }
  }

  async refreshAccessToken(apiClient: AxiosInstance): Promise<string> {
    // Prevent multiple simultaneous refresh requests
    if (this.isRefreshing && this.refreshPromise) {
      return this.refreshPromise;
    }

    this.isRefreshing = true;
    this.refreshPromise = this._doRefresh(apiClient);

    try {
      const newAccessToken = await this.refreshPromise;
      return newAccessToken;
    } finally {
      this.isRefreshing = false;
      this.refreshPromise = null;
    }
  }

  private async _doRefresh(apiClient: AxiosInstance): Promise<string> {
    const refreshToken = this.getRefreshToken();

    if (!refreshToken) {
      throw new Error('No refresh token available');
    }

    try {
      // Call refresh endpoint (Token rotation)
      const response = await apiClient.post<TokenResponse>('/auth/refresh', {
        refreshToken,
      });

      const { accessToken, cognitoAccessToken, refreshToken: newRefreshToken } = response.data;

      // Update tokens (both access and refresh are rotated)
      this.setTokens(accessToken, newRefreshToken, cognitoAccessToken);

      return accessToken;
    } catch (error) {
      // Refresh failed - clear tokens and redirect to login
      this.clearTokens();
      throw error;
    }
  }
}

// Create token manager instance
const tokenManager = new TokenManager();

// Create Axios instance
const apiClient: AxiosInstance = axios.create({
  baseURL: `${API_BASE_URL}/v1`,
  timeout: 30000, // 30 seconds
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor: Add access token to requests
apiClient.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const accessToken = tokenManager.getAccessToken();

    if (accessToken) {
      config.headers.Authorization = `Bearer ${accessToken}`;
    }

    // Add request ID for tracing
    config.headers['X-Request-ID'] = crypto.randomUUID();

    return config;
  },
  error => {
    return Promise.reject(error);
  }
);

// Response interceptor: Handle token refresh on 401
apiClient.interceptors.response.use(
  response => {
    // Success response - return as-is
    return response;
  },
  async (error: AxiosError<ErrorResponse>) => {
    const originalRequest = error.config as InternalAxiosRequestConfig & { _retry?: boolean };

    // Check if error is 401 Unauthorized and we haven't retried yet
    if (error.response?.status === 401 && !originalRequest._retry) {
      // Don't try to refresh token for auth endpoints (login, signup, etc.)
      const isAuthEndpoint = originalRequest.url?.startsWith('/auth/');

      if (isAuthEndpoint) {
        // Let the error bubble up to the login form
        const normalizedError = {
          status: error.response?.status || 500,
          error: error.response?.data?.error || 'AUTHENTICATION_FAILED',
          message: error.response?.data?.message || error.message || 'Invalid email or password',
          details: error.response?.data?.details || {},
        };
        return Promise.reject(normalizedError);
      }

      // Check if this is the refresh endpoint itself failing
      if (originalRequest.url?.includes('/auth/refresh')) {
        // Refresh token is invalid - redirect to login only if not already on auth page
        tokenManager.clearTokens();
        if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/auth/')) {
          window.location.href = '/auth/signin';
        }
        return Promise.reject(error);
      }

      // Mark request as retried
      originalRequest._retry = true;

      try {
        // Refresh access token
        const newAccessToken = await tokenManager.refreshAccessToken(apiClient);

        // Update Authorization header
        originalRequest.headers.Authorization = `Bearer ${newAccessToken}`;

        // Retry original request with new token
        return apiClient(originalRequest);
      } catch (refreshError) {
        // Refresh failed - redirect to login only if not already on auth page
        if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/auth/')) {
          window.location.href = '/auth/signin';
        }
        return Promise.reject(refreshError);
      }
    }

    // Normalize error response (handle FastAPI's detail structure)
    // FastAPI returns errors as: { "detail": "message" } for string detail
    // or { "detail": { "error": "...", "message": "..." } } for dict detail
    const data = error.response?.data;
    const detail = data?.detail;

    // Extract message: handle string detail, dict detail, or top-level message
    let errorMessage: string;
    if (typeof detail === 'string') {
      errorMessage = detail;
    } else if (typeof detail === 'object' && detail?.message) {
      errorMessage = detail.message;
    } else if (data?.message) {
      errorMessage = data.message;
    } else {
      errorMessage = error.message || 'An unexpected error occurred';
    }

    const normalizedError = {
      status: error.response?.status || 500,
      error: (typeof detail === 'object' ? detail?.error : null) || data?.error || 'UNKNOWN_ERROR',
      message: errorMessage,
      details: (typeof detail === 'object' ? detail?.details : null) || data?.details || {},
    };

    return Promise.reject(normalizedError);
  }
);

// Export API client and token manager
export { apiClient, tokenManager };

// MFA challenge response type
interface MFAChallengeResponse {
  mfaRequired: boolean;
  challengeName: string;
  session: string;
  message: string;
}

// Convenience methods for common operations
export const api = {
  // Authentication
  signIn: async (email: string, password: string): Promise<TokenResponse> => {
    const response = await apiClient.post<TokenResponse | MFAChallengeResponse>('/auth/signin', {
      email,
      password,
    });

    // Check if MFA is required
    const data = response.data as MFAChallengeResponse;
    if (data.mfaRequired) {
      // Throw MFA challenge as an "error" so the signin page can handle it
      throw {
        mfaRequired: true,
        session: data.session,
        challengeName: data.challengeName,
        message: data.message,
      };
    }

    // Store tokens (including cognitoAccessToken for MFA operations)
    const tokenData = response.data as TokenResponse;
    tokenManager.setTokens(
      tokenData.accessToken,
      tokenData.refreshToken,
      tokenData.cognitoAccessToken
    );

    return tokenData;
  },

  // Updated signUp for solo/team signup
  signUp: async (
    email: string,
    password: string,
    companyName: string | undefined,
    acceptTerms: boolean,
    acceptPrivacy: boolean,
    acceptDpa: boolean,
    marketingConsent: boolean = false,
    turnstileToken?: string,
    signupType: 'solo' | 'team' = 'team',
    fullName?: string
  ): Promise<void> => {
    await apiClient.post('/auth/signup', {
      email,
      password,
      companyName,
      acceptTerms,
      acceptPrivacy,
      acceptDpa,
      marketingConsent,
      turnstileToken,
      signupType,
      fullName,
    });
  },

  signOut: (): void => {
    tokenManager.clearTokens();
    if (typeof window !== 'undefined') {
      window.location.href = '/auth/signin';
    }
  },

  verifyEmail: async (email: string, code: string): Promise<void> => {
    await apiClient.post('/auth/verify-email', {
      email,
      code,
    });
  },

  resendVerificationCode: async (email: string): Promise<void> => {
    await apiClient.post('/auth/resend-verification-code', {
      email,
    });
  },

  forgotPassword: async (email: string): Promise<void> => {
    await apiClient.post('/auth/forgot-password', {
      email,
    });
  },

  resetPassword: async (email: string, code: string, newPassword: string): Promise<void> => {
    await apiClient.post('/auth/reset-password', {
      email,
      code,
      newPassword,
    });
  },

  // Generic HTTP methods
  get: <T = unknown>(url: string, config?: AxiosRequestConfig) => apiClient.get<T>(url, config),
  post: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    apiClient.post<T>(url, data, config),
  put: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    apiClient.put<T>(url, data, config),
  patch: <T = unknown>(url: string, data?: unknown, config?: AxiosRequestConfig) =>
    apiClient.patch<T>(url, data, config),
  delete: <T = unknown>(url: string, config?: AxiosRequestConfig) =>
    apiClient.delete<T>(url, config),
};

export default api;
