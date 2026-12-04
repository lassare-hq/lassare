/**
 * AWS Cognito Integration Service
 *
 * Provides direct integration with AWS Cognito using aws-amplify v6.
 * Handles user authentication, email verification, and password reset flows.
 *
 * Features:
 * - Sign up with email/password
 * - Email verification
 * - Sign in with JWT token generation
 * - Password reset flow
 * - Cognito error handling and transformation
 *
 * Integration: Uses aws-amplify v6 Auth module for direct Cognito communication.
 * Backend Cognito triggers (pre-signup, post-confirmation) still execute for
 * company creation and welcome emails.
 */

import { Amplify } from 'aws-amplify';
import {
  signUp as amplifySignUp,
  signIn as amplifySignIn,
  confirmSignUp as amplifyConfirmSignUp,
  resetPassword as amplifyResetPassword,
  confirmResetPassword as amplifyConfirmResetPassword,
  signOut as amplifySignOut,
  resendSignUpCode as amplifyResendSignUpCode,
  fetchAuthSession,
  getCurrentUser,
} from 'aws-amplify/auth';

// ============================================================================
// Configuration
// ============================================================================

/**
 * Configure AWS Amplify with Cognito User Pool settings.
 * Call this once during app initialization (e.g., in _app.tsx or layout.tsx).
 */
export function configureCognito(): void {
  const userPoolId = process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID;
  const userPoolClientId = process.env.NEXT_PUBLIC_COGNITO_USER_POOL_CLIENT_ID;

  if (!userPoolId || !userPoolClientId) {
    console.error(
      'Cognito configuration missing. Set NEXT_PUBLIC_COGNITO_USER_POOL_ID and NEXT_PUBLIC_COGNITO_USER_POOL_CLIENT_ID'
    );
    return;
  }

  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId,
        userPoolClientId,
        // Optional: Identity Pool for AWS resource access
        // identityPoolId: process.env.NEXT_PUBLIC_COGNITO_IDENTITY_POOL_ID,
      },
    },
  });

  console.info('Amplify Cognito configured successfully');
}

// ============================================================================
// Types
// ============================================================================

export interface SignUpResult {
  userId?: string;
  isSignUpComplete: boolean;
  nextStep: {
    signUpStep: string;
    codeDeliveryDetails?: {
      destination?: string;
      deliveryMedium?: string;
      attributeName?: string;
    };
  };
}

export interface SignInResult {
  isSignedIn: boolean;
  nextStep: {
    signInStep: string;
  };
}

export interface AuthTokens {
  accessToken: string;
  idToken?: string;
  // Note: refreshToken not included - aws-amplify v6 handles refresh automatically
}

export interface CognitoError {
  code: string;
  message: string;
  name: string;
}

// ============================================================================
// Error Handling
// ============================================================================

/**
 * Transform Cognito error codes to user-friendly messages.
 */
function handleCognitoError(error: any): never {
  const cognitoError = error as CognitoError;
  const errorCode = cognitoError.name || cognitoError.code || 'UnknownError';

  // Map Cognito error codes to user-friendly messages
  const errorMessages: Record<string, string> = {
    // Sign Up errors
    UsernameExistsException: 'An account with this email already exists. Please sign in instead.',
    InvalidPasswordException:
      'Password does not meet requirements. Must be at least 8 characters with uppercase, lowercase, number, and special character.',
    InvalidParameterException: 'Invalid input. Please check your information and try again.',

    // Sign In errors
    UserNotConfirmedException:
      'Email not verified. Please check your email for the verification code.',
    NotAuthorizedException: 'Incorrect email or password. Please try again.',
    UserNotFoundException: 'No account found with this email. Please sign up first.',

    // Verification errors
    CodeMismatchException: 'Invalid verification code. Please check and try again.',
    ExpiredCodeException: 'Verification code has expired. Please request a new one.',

    // Password Reset errors
    LimitExceededException: 'Too many attempts. Please try again later.',
    CodeDeliveryFailureException: 'Failed to send verification code. Please try again.',

    // Generic errors
    NetworkError: 'Network error. Please check your connection and try again.',
    TooManyRequestsException: 'Too many requests. Please wait a moment and try again.',
  };

  const friendlyMessage =
    errorMessages[errorCode] ||
    cognitoError.message ||
    'An unexpected error occurred. Please try again.';

  throw new Error(friendlyMessage);
}

// ============================================================================
// Authentication Methods
// ============================================================================

/**
 * Sign up a new user with email and password.
 *
 * Triggers Cognito pre-signup Lambda to create Company record.
 * Sends email verification code.
 *
 * @param email - User email address
 * @param password - Password (must meet the password complexity requirements)
 * @param companyName - Company name for workspace creation
 * @returns Sign up result with verification instructions
 */
export async function signUp(
  email: string,
  password: string,
  companyName: string
): Promise<SignUpResult> {
  try {
    const result = await amplifySignUp({
      username: email,
      password,
      options: {
        userAttributes: {
          email,
          // Custom attribute for company name (triggers pre-signup Lambda)
          'custom:company_name': companyName,
        },
      },
    });

    return {
      userId: result.userId,
      isSignUpComplete: result.isSignUpComplete,
      nextStep: {
        signUpStep: result.nextStep.signUpStep,
        codeDeliveryDetails:
          'codeDeliveryDetails' in result.nextStep
            ? result.nextStep.codeDeliveryDetails
            : undefined,
      },
    };
  } catch (error) {
    console.error('Cognito signUp failed:', error);
    handleCognitoError(error);
  }
}

/**
 * Confirm email verification code.
 *
 * Triggers Cognito post-confirmation Lambda to send welcome email.
 * Grants API access after successful verification.
 *
 * @param email - User email address
 * @param code - 6-digit verification code from email
 */
export async function confirmSignUp(email: string, code: string): Promise<void> {
  try {
    await amplifyConfirmSignUp({
      username: email,
      confirmationCode: code,
    });
  } catch (error) {
    console.error('Cognito confirmSignUp failed:', error);
    handleCognitoError(error);
  }
}

/**
 * Resend email verification code.
 *
 * @param email - User email address
 */
export async function resendVerificationCode(email: string): Promise<void> {
  try {
    await amplifyResendSignUpCode({
      username: email,
    });
  } catch (error) {
    console.error('Cognito resendSignUpCode failed:', error);
    handleCognitoError(error);
  }
}

/**
 * Sign in user with email and password.
 *
 * Returns JWT tokens (access token + refresh token).
 *
 * @param email - User email address
 * @param password - User password
 * @returns Sign in result
 */
export async function signIn(email: string, password: string): Promise<SignInResult> {
  try {
    const result = await amplifySignIn({
      username: email,
      password,
    });

    return {
      isSignedIn: result.isSignedIn,
      nextStep: {
        signInStep: result.nextStep.signInStep,
      },
    };
  } catch (error) {
    console.error('Cognito signIn failed:', error);
    handleCognitoError(error);
  }
}

/**
 * Get current authentication tokens.
 *
 * Returns JWT access token (1hr expiry) and refresh token (7d expiry).
 *
 * @returns Auth tokens or null if not authenticated
 */
export async function getAuthTokens(): Promise<AuthTokens | null> {
  try {
    const session = await fetchAuthSession();

    if (!session.tokens) {
      return null;
    }

    return {
      accessToken: session.tokens.accessToken.toString(),
      // Note: aws-amplify v6 does not expose refreshToken via fetchAuthSession
      idToken: session.tokens.idToken?.toString(),
    };
  } catch (error) {
    console.error('Failed to get auth tokens:', error);
    return null;
  }
}

/**
 * Get current authenticated user info.
 *
 * @returns User info or null if not authenticated
 */
export async function getCurrentUserInfo(): Promise<{
  userId: string;
  username: string;
} | null> {
  try {
    const user = await getCurrentUser();
    return {
      userId: user.userId,
      username: user.username,
    };
  } catch (error) {
    console.error('Failed to get current user:', error);
    return null;
  }
}

/**
 * Sign out current user.
 *
 * Clears local session and Cognito tokens.
 */
export async function signOut(): Promise<void> {
  try {
    await amplifySignOut();
  } catch (error) {
    console.error('Cognito signOut failed:', error);
    // Don't throw - always clear local state even if Cognito call fails
  }
}

/**
 * Initiate password reset flow.
 *
 * Sends password reset code to user email.
 * Rate limited to 3 attempts per hour per email.
 *
 * @param email - User email address
 */
export async function forgotPassword(email: string): Promise<void> {
  try {
    await amplifyResetPassword({
      username: email,
    });
  } catch (error) {
    console.error('Cognito resetPassword failed:', error);
    handleCognitoError(error);
  }
}

/**
 * Confirm password reset with code.
 *
 * @param email - User email address
 * @param code - 6-digit reset code from email
 * @param newPassword - New password (must meet the password complexity requirements)
 */
export async function confirmPasswordReset(
  email: string,
  code: string,
  newPassword: string
): Promise<void> {
  try {
    await amplifyConfirmResetPassword({
      username: email,
      confirmationCode: code,
      newPassword,
    });
  } catch (error) {
    console.error('Cognito confirmResetPassword failed:', error);
    handleCognitoError(error);
  }
}

// ============================================================================
// Helper Functions
// ============================================================================

/**
 * Check if user is authenticated.
 *
 * @returns true if user has valid session, false otherwise
 */
export async function isAuthenticated(): Promise<boolean> {
  try {
    const session = await fetchAuthSession();
    return !!session.tokens;
  } catch (error) {
    return false;
  }
}

/**
 * Refresh authentication session.
 *
 * Automatically called by Amplify when access token expires.
 * Uses refresh token to get new access token token rotation.
 *
 * @returns New auth tokens or null if refresh failed
 */
export async function refreshSession(): Promise<AuthTokens | null> {
  try {
    // Force refresh by passing forceRefresh option
    const session = await fetchAuthSession({ forceRefresh: true });

    if (!session.tokens) {
      return null;
    }

    return {
      accessToken: session.tokens.accessToken.toString(),
      // Note: aws-amplify v6 does not expose refreshToken via fetchAuthSession
      idToken: session.tokens.idToken?.toString(),
    };
  } catch (error) {
    console.error('Failed to refresh session:', error);
    return null;
  }
}

// ============================================================================
// Exports
// ============================================================================

export default {
  // Configuration
  configureCognito,

  // Authentication
  signUp,
  confirmSignUp,
  resendVerificationCode,
  signIn,
  signOut,
  getAuthTokens,
  getCurrentUserInfo,
  isAuthenticated,
  refreshSession,

  // Password Reset
  forgotPassword,
  confirmPasswordReset,
};
