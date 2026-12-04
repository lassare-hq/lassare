/**
 * useTimezone Hook
 *
 * Provides timezone context for components throughout the app.
 * Fetches user preferences and company settings to determine effective timezone.
 */

import { useState, useEffect, useCallback } from 'react';
import { useAuth } from '@/contexts/AuthContext';
import api from '@/services/api-client';
import {
  TimezoneContext,
  createDefaultContext,
  formatDateTime,
  formatDate,
  formatTime,
  formatRelativeTime,
  formatQuietHoursTime,
  getEffectiveTimezone,
  isInheritedTimezone,
  getTimezoneDisplayName,
} from '@/utils/timezone';

interface UseTimezoneResult {
  /** Timezone context for formatting functions */
  context: TimezoneContext;
  /** Whether timezone data is still loading */
  isLoading: boolean;
  /** The effective timezone being used */
  effectiveTimezone: string;
  /** Whether user is using inherited (company) timezone */
  isInherited: boolean;
  /** Display name for the effective timezone */
  displayName: string;
  /** Update user's timezone preference */
  setUserTimezone: (timezone: string | null) => Promise<void>;
  /** Format helpers bound to current context */
  formatDateTime: (timestamp: string | Date | null | undefined, showTimezone?: boolean) => string;
  formatDate: (timestamp: string | Date | null | undefined) => string;
  formatTime: (timestamp: string | Date | null | undefined, showTimezone?: boolean) => string;
  formatRelative: (timestamp: string | Date | null | undefined) => string;
  formatQuietHours: (time24h: string, showInherited?: boolean) => string;
}

export function useTimezone(): UseTimezoneResult {
  const { isAuthenticated, user } = useAuth();
  const [context, setContext] = useState<TimezoneContext>(createDefaultContext());
  const [isLoading, setIsLoading] = useState(true);

  // Fetch timezone settings
  useEffect(() => {
    const fetchTimezoneSettings = async () => {
      if (!isAuthenticated) {
        setIsLoading(false);
        return;
      }

      try {
        const prefsResponse = await api.get<{ preferences: { timezone?: string | null } }>('/users/me/preferences');
        const userTimezone = prefsResponse.data?.preferences?.timezone || null;

        setContext({
          userTimezone,
          companyTimezone: user?.company?.timezone || 'UTC',
        });
      } catch (error) {
        console.warn('Failed to fetch timezone settings:', error);
        // Keep default context
      } finally {
        setIsLoading(false);
      }
    };

    fetchTimezoneSettings();
  }, [isAuthenticated, user?.company?.timezone]);

  // Update user timezone preference
  const setUserTimezone = useCallback(async (timezone: string | null) => {
    try {
      await api.put('/users/me/preferences', {
        preferences: { timezone },
      });

      setContext((prev) => ({
        ...prev,
        userTimezone: timezone,
      }));
    } catch (error) {
      console.error('Failed to update timezone preference:', error);
      throw error;
    }
  }, []);

  // Bound format helpers
  const boundFormatDateTime = useCallback(
    (timestamp: string | Date | null | undefined, showTimezone = true) =>
      formatDateTime(timestamp, context, showTimezone),
    [context]
  );

  const boundFormatDate = useCallback(
    (timestamp: string | Date | null | undefined) => formatDate(timestamp, context),
    [context]
  );

  const boundFormatTime = useCallback(
    (timestamp: string | Date | null | undefined, showTimezone = true) =>
      formatTime(timestamp, context, showTimezone),
    [context]
  );

  const boundFormatRelative = useCallback(
    (timestamp: string | Date | null | undefined) => formatRelativeTime(timestamp, context),
    [context]
  );

  const boundFormatQuietHours = useCallback(
    (time24h: string, showInherited = true) => formatQuietHoursTime(time24h, context, showInherited),
    [context]
  );

  return {
    context,
    isLoading,
    effectiveTimezone: getEffectiveTimezone(context),
    isInherited: isInheritedTimezone(context),
    displayName: getTimezoneDisplayName(getEffectiveTimezone(context)),
    setUserTimezone,
    formatDateTime: boundFormatDateTime,
    formatDate: boundFormatDate,
    formatTime: boundFormatTime,
    formatRelative: boundFormatRelative,
    formatQuietHours: boundFormatQuietHours,
  };
}

export default useTimezone;
