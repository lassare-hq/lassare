/**
 * Authentication Context Provider
 *
 * Manages user authentication state across the application.
 *
 * Features:
 * - User session management
 * - Sign in/sign out
 * - Token refresh handling
 * - User profile data
 * - Loading and error states
 *
 * Integration with API client (api-client.ts) for token management.
 */

'use client';

import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { api, tokenManager } from '../services/api-client';
import {
  requestNotificationPermission,
  hasAskedPermission,
  isNotificationSupported,
} from '../utils/browser-notifications';

// API Error type
interface APIError extends Error {
  status?: number;
}

// Company data included in user response
export interface UserCompany {
  name?: string;
  timezone?: string;
  status?: string;
  closureRequestedAt?: string;
  closureEffectiveAt?: string;
  daysUntilDeletion?: number;
}

// User type (matches backend User model)
export interface User {
  userId: string;
  cognitoUserId: string;
  companyId: string;
  email: string;
  fullName?: string;
  avatarUrl?: string;
  role: 'admin' | 'developer' | 'coder' | 'member';
  environmentAccess: string[];
  active: boolean;
  createdAt: string;
  lastLoginAt?: string;
  // MFA status
  mfaEnabled?: boolean;
  // Company ownership
  isOwner?: boolean;
  // Legal compliance
  termsVersion?: string;
  termsAcceptedAt?: string;
  privacyVersion?: string;
  privacyAcceptedAt?: string;
  dpaVersion?: string;
  dpaAcceptedAt?: string;
  // Current versions (from config)
  currentTermsVersion?: string;
  currentPrivacyVersion?: string;
  currentDpaVersion?: string;
  // Company data (for ASK_ONLY_MODE sidebar logic)
  company?: UserCompany;
}

// Auth context type
interface AuthContextType {
  // State
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  error: string | null;

  // Actions
  signIn: (email: string, password: string) => Promise<void>;
  // Updated signUp to include signupType and fullName
  signUp: (
    email: string,
    password: string,
    companyName: string | undefined,
    acceptTerms: boolean,
    acceptPrivacy: boolean,
    acceptDpa: boolean,
    marketingConsent?: boolean,
    turnstileToken?: string,
    signupType?: 'solo' | 'team',
    fullName?: string
  ) => Promise<void>;
  signOut: () => void;
  refreshUser: () => Promise<void>;
  clearError: () => void;

  // User permissions helpers
  isAdmin: () => boolean;
  isCoder: () => boolean;
  isOwner: () => boolean;
  hasEnvironmentAccess: (environment: string) => boolean;
}

// Create context
const AuthContext = createContext<AuthContextType | undefined>(undefined);

// Provider props
interface AuthProviderProps {
  children: React.ReactNode;
}

// Decode JWT payload without verification (for display only — all API calls validate server-side)
function decodeJwtClaims(token: string): Record<string, any> | null {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    let payload = parts[1];
    // Add padding if needed
    const padding = 4 - (payload.length % 4);
    if (padding !== 4) payload += '='.repeat(padding);
    return JSON.parse(atob(payload));
  } catch {
    return null;
  }
}

// Build a partial User from JWT claims (instant, no API call)
function userFromToken(token: string): User | null {
  const claims = decodeJwtClaims(token);
  if (!claims?.company_id || !claims?.user_id || !claims?.email) return null;
  const envStr = claims.environment_access || '';
  return {
    userId: claims.user_id,
    cognitoUserId: claims.sub,
    companyId: claims.company_id,
    email: claims.email,
    role: claims.role || 'developer',
    environmentAccess: envStr ? envStr.split(',') : [],
    active: true,
    createdAt: claims.iat?.toString(),
  };
}

// Provider component
export function AuthProvider({ children }: AuthProviderProps): React.JSX.Element {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Check if user is authenticated
  const isAuthenticated = user !== null;

  // Fetch full user profile from backend (non-blocking enrichment)
  const fetchUser = useCallback(async (): Promise<void> => {
    try {
      // Call /auth/me endpoint to get full user profile
      const response = await api.get<User>('/auth/me');
      setUser(response.data);
      setError(null);
    } catch (err) {
      console.error('Failed to fetch user:', err);
      // If 401, clear tokens and user (session expired)
      const error = err as APIError;
      if (error.status === 401) {
        tokenManager.clearTokens();
        setUser(null);
      }
      // On other errors, keep the token-based user (partial data is better than none)
    }
  }, []);

  // Initialize auth state on mount
  useEffect(() => {
    const initAuth = async () => {
      // Check if we have tokens
      const refreshToken = tokenManager.getRefreshToken();
      const accessToken = tokenManager.getAccessToken();

      if (!refreshToken) {
        setIsLoading(false);
        return;
      }

      // Instantly set user from JWT claims (no API call needed)
      if (accessToken) {
        const tokenUser = userFromToken(accessToken);
        if (tokenUser) {
          setUser(tokenUser);
          setIsLoading(false);
          // Fetch full profile in background (adds fullName, avatar, etc.)
          fetchUser();
          return;
        }
      }

      // Fallback: no valid access token, must call API (triggers token refresh)
      await fetchUser();
      setIsLoading(false);
    };

    initAuth();
  }, [fetchUser]);

  // Sign in
  const signIn = useCallback(
    async (email: string, password: string): Promise<void> => {
      setIsLoading(true);
      setError(null);

      try {
        // Call sign in API (stores tokens internally)
        await api.signIn(email, password);

        // Fetch user profile
        await fetchUser();

        // Request notification permission after successful login
        // Only ask once per browser, not on signup (to avoid overwhelming new users)
        if (isNotificationSupported() && !hasAskedPermission()) {
          // Delay slightly to let the UI settle after login
          setTimeout(() => {
            requestNotificationPermission().catch((err) => {
              console.warn('Failed to request notification permission:', err);
            });
          }, 2000);
        }
      } catch (err: any) {
        console.error('Sign in failed:', err);
        // Handle both Error instances and normalized API error objects
        const errorMessage = err?.message || (err instanceof Error ? err.message : 'Sign in failed');
        setError(errorMessage);
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    [fetchUser]
  );

  // Sign up (Updated for solo/team signup)
  const signUp = useCallback(
    async (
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
      setIsLoading(true);
      setError(null);

      try {
        // Call sign up API with legal acceptance, captcha token, signupType, and fullName
        await api.signUp(
          email,
          password,
          companyName,
          acceptTerms,
          acceptPrivacy,
          acceptDpa,
          marketingConsent,
          turnstileToken,
          signupType,
          fullName
        );

        // Note: User must verify email before signing in
        // Don't automatically sign in after signup
      } catch (err: any) {
        console.error('Sign up failed:', err);
        // Handle both Error instances and normalized API error objects
        const errorMessage = err?.message || (err instanceof Error ? err.message : 'Sign up failed');
        setError(errorMessage);
        throw err;
      } finally {
        setIsLoading(false);
      }
    },
    []
  );

  // Sign out
  const signOut = useCallback((): void => {
    // Clear user state
    setUser(null);
    setError(null);

    // Clear tokens and redirect (handled by api-client)
    api.signOut();
  }, []);

  // Refresh user profile
  const refreshUser = useCallback(async (): Promise<void> => {
    await fetchUser();
  }, [fetchUser]);

  // Clear error
  const clearError = useCallback((): void => {
    setError(null);
  }, []);

  // Helper: Check if user is admin
  const isAdmin = useCallback((): boolean => {
    return user?.role === 'admin';
  }, [user]);

  // Helper: Check if user is coder (member is deprecated alias)
  const isCoder = useCallback((): boolean => {
    return user?.role === 'coder' || user?.role === 'member';
  }, [user]);

  // Helper: Check if user is company owner
  const isOwner = useCallback((): boolean => {
    return user?.isOwner === true;
  }, [user]);

  // Helper: Check if user has access to environment
  const hasEnvironmentAccess = useCallback(
    (environment: string): boolean => {
      if (!user) return false;

      // Admins have access to all environments
      if (user.role === 'admin') return true;

      return user.environmentAccess.includes(environment);
    },
    [user]
  );

  // Context value
  const value: AuthContextType = {
    // State
    user,
    isAuthenticated,
    isLoading,
    error,

    // Actions
    signIn,
    signUp,
    signOut,
    refreshUser,
    clearError,

    // Helpers
    isAdmin,
    isCoder,
    isOwner,
    hasEnvironmentAccess,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// Hook to use auth context
export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);

  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }

  return context;
}

// Example usage in components:
/**
 * // In _app.tsx or layout.tsx:
 * import { AuthProvider } from '@/contexts/AuthContext';
 *
 * function App({ Component, pageProps }) {
 *   return (
 *     <AuthProvider>
 *       <Component {...pageProps} />
 *     </AuthProvider>
 *   );
 * }
 *
 * // In a component:
 * import { useAuth } from '@/contexts/AuthContext';
 *
 * function Dashboard() {
 *   const { user, isAuthenticated, isAdmin, signOut } = useAuth();
 *
 *   if (!isAuthenticated) {
 *     return <Redirect to="/auth/signin" />;
 *   }
 *
 *   return (
 *     <div>
 *       <h1>Welcome, {user.fullName || user.email}!</h1>
 *       {isAdmin() && <AdminPanel />}
 *       <button onClick={signOut}>Sign Out</button>
 *     </div>
 *   );
 * }
 *
 * // Protected route:
 * function ProtectedPage() {
 *   const { isAuthenticated, hasEnvironmentAccess } = useAuth();
 *
 *   if (!isAuthenticated) {
 *     return <Redirect to="/auth/signin" />;
 *   }
 *
 *   if (!hasEnvironmentAccess('production')) {
 *     return <AccessDenied />;
 *   }
 *
 *   return <ProductionSettings />;
 * }
 */

export default AuthContext;
