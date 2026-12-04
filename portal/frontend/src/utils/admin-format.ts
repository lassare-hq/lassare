/**
 * Admin Portal Formatting Utilities
 *
 * Provides consistent date/time formatting for the admin portal.
 * Uses the same Intl.DateTimeFormat approach as the customer portal
 * for visual consistency, but always displays in UTC (admin context).
 */

/**
 * Format a timestamp for admin display (UTC timezone)
 *
 * @example "Jan 19, 2026, 2:30 PM UTC"
 */
export function formatAdminDateTime(
  timestamp: string | Date | null | undefined,
  showTimezone = true
): string {
  if (!timestamp) return '—';

  try {
    const date = typeof timestamp === 'string' ? new Date(timestamp) : timestamp;

    const options: Intl.DateTimeFormatOptions = {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
      timeZone: 'UTC',
    };

    if (showTimezone) {
      options.timeZoneName = 'short';
    }

    return new Intl.DateTimeFormat('en-US', options).format(date);
  } catch (error) {
    console.warn('Failed to format admin timestamp:', error);
    return String(timestamp);
  }
}

/**
 * Format a date only for admin display (UTC timezone)
 *
 * @example "Jan 19, 2026"
 */
export function formatAdminDate(timestamp: string | Date | null | undefined): string {
  if (!timestamp) return '—';

  try {
    const date = typeof timestamp === 'string' ? new Date(timestamp) : timestamp;

    return new Intl.DateTimeFormat('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      timeZone: 'UTC',
    }).format(date);
  } catch (error) {
    console.warn('Failed to format admin date:', error);
    return String(timestamp);
  }
}

/**
 * Format a time only for admin display (UTC timezone)
 *
 * @example "2:30 PM UTC"
 */
export function formatAdminTime(
  timestamp: string | Date | null | undefined,
  showTimezone = true
): string {
  if (!timestamp) return '—';

  try {
    const date = typeof timestamp === 'string' ? new Date(timestamp) : timestamp;

    const options: Intl.DateTimeFormatOptions = {
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
      timeZone: 'UTC',
    };

    if (showTimezone) {
      options.timeZoneName = 'short';
    }

    return new Intl.DateTimeFormat('en-US', options).format(date);
  } catch (error) {
    console.warn('Failed to format admin time:', error);
    return String(timestamp);
  }
}
