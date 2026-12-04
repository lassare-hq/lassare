/**
 * Timezone Utilities
 *
 * Provides timezone-aware date/time formatting for the Customer Portal.
 *
 * Architecture:
 * - Company has a default timezone (e.g., "Europe/Rome")
 * - User can override with their own timezone preference
 * - If user timezone is null, company timezone is used
 * - All timestamps are stored in UTC, displayed in user's effective timezone
 */

export interface TimezoneContext {
  /** User's timezone preference (null = use company default) */
  userTimezone: string | null;
  /** Company's default timezone */
  companyTimezone: string;
}

/**
 * Get the effective timezone for display
 * User timezone takes precedence over company timezone
 */
export function getEffectiveTimezone(context: TimezoneContext): string {
  return context.userTimezone || context.companyTimezone || 'UTC';
}

/**
 * Check if user is using inherited (company) timezone
 */
export function isInheritedTimezone(context: TimezoneContext): boolean {
  return context.userTimezone === null || context.userTimezone === undefined;
}

/**
 * Format a UTC timestamp to the user's effective timezone
 *
 * @param utcTimestamp - ISO 8601 timestamp (e.g., "2025-12-07T14:30:00Z")
 * @param context - Timezone context with user and company timezones
 * @param options - Intl.DateTimeFormat options
 * @returns Formatted date/time string
 */
export function formatInTimezone(
  utcTimestamp: string | Date | null | undefined,
  context: TimezoneContext,
  options: Intl.DateTimeFormatOptions = {}
): string {
  if (!utcTimestamp) return '—';

  try {
    const date = typeof utcTimestamp === 'string' ? new Date(utcTimestamp) : utcTimestamp;
    const timezone = getEffectiveTimezone(context);

    const defaultOptions: Intl.DateTimeFormatOptions = {
      timeZone: timezone,
      ...options,
    };

    // Use browser locale (undefined = auto-detect from navigator.language)
    return new Intl.DateTimeFormat(undefined, defaultOptions).format(date);
  } catch (error) {
    console.warn('Failed to format timestamp:', error);
    return String(utcTimestamp);
  }
}

/**
 * Format a timestamp with date and time
 *
 * @example "Dec 7, 2025, 3:30 PM CET"
 */
export function formatDateTime(
  utcTimestamp: string | Date | null | undefined,
  context: TimezoneContext,
  showTimezone = true
): string {
  const options: Intl.DateTimeFormatOptions = {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  };

  if (showTimezone) {
    options.timeZoneName = 'short';
  }

  return formatInTimezone(utcTimestamp, context, options);
}

/**
 * Format a timestamp with date only
 *
 * @example "Dec 7, 2025"
 */
export function formatDate(
  utcTimestamp: string | Date | null | undefined,
  context: TimezoneContext
): string {
  return formatInTimezone(utcTimestamp, context, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

/**
 * Format a timestamp with time only
 *
 * @example "3:30 PM CET"
 */
export function formatTime(
  utcTimestamp: string | Date | null | undefined,
  context: TimezoneContext,
  showTimezone = true
): string {
  const options: Intl.DateTimeFormatOptions = {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  };

  if (showTimezone) {
    options.timeZoneName = 'short';
  }

  return formatInTimezone(utcTimestamp, context, options);
}

/**
 * Format a relative time (e.g., "5 minutes ago", "2 hours ago")
 * Falls back to absolute time for older dates
 */
export function formatRelativeTime(
  utcTimestamp: string | Date | null | undefined,
  context: TimezoneContext
): string {
  if (!utcTimestamp) return '—';

  try {
    const date = typeof utcTimestamp === 'string' ? new Date(utcTimestamp) : utcTimestamp;
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMins / 60);
    const diffDays = Math.floor(diffHours / 24);

    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffHours < 24) return `${diffHours}h ago`;
    if (diffDays < 7) return `${diffDays}d ago`;

    // For older dates, show the formatted date
    return formatDate(date, context);
  } catch (error) {
    console.warn('Failed to format relative time:', error);
    return String(utcTimestamp);
  }
}

/**
 * Format time for quiet hours display (HH:MM in 24h format)
 *
 * @param time24h - Time in 24h format (e.g., "09:00", "21:30")
 * @param context - Timezone context
 * @returns Formatted time with timezone indicator
 *
 * @example "9:00 AM (your time)" or "9:00 AM CET"
 */
export function formatQuietHoursTime(
  time24h: string,
  context: TimezoneContext,
  showInherited = true
): string {
  try {
    // Parse HH:MM
    const [hours, minutes] = time24h.split(':').map(Number);

    // Create a date object in the user's timezone for formatting
    const today = new Date();
    today.setHours(hours, minutes, 0, 0);

    const timezone = getEffectiveTimezone(context);
    const formatter = new Intl.DateTimeFormat('en-US', {
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
      timeZone: timezone,
    });

    const formattedTime = formatter.format(today);
    const isInherited = isInheritedTimezone(context);

    if (showInherited && isInherited) {
      return `${formattedTime} (company default)`;
    }

    return formattedTime;
  } catch (error) {
    console.warn('Failed to format quiet hours time:', error);
    return time24h;
  }
}

/**
 * Get timezone display name
 *
 * @example "Central European Time (CET)" or "Eastern Standard Time (EST)"
 */
export function getTimezoneDisplayName(timezone: string): string {
  try {
    const now = new Date();
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      timeZoneName: 'long',
    });

    const parts = formatter.formatToParts(now);
    const tzName = parts.find((p) => p.type === 'timeZoneName')?.value || timezone;

    // Also get short name
    const shortFormatter = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      timeZoneName: 'short',
    });
    const shortParts = shortFormatter.formatToParts(now);
    const tzShort = shortParts.find((p) => p.type === 'timeZoneName')?.value || '';

    if (tzShort && tzShort !== tzName) {
      return `${tzName} (${tzShort})`;
    }
    return tzName;
  } catch (error) {
    return timezone;
  }
}

/**
 * Get current offset from UTC for a timezone
 *
 * @example "+01:00" or "-05:00"
 */
export function getTimezoneOffset(timezone: string): string {
  try {
    const now = new Date();
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: timezone,
      timeZoneName: 'longOffset',
    });

    const parts = formatter.formatToParts(now);
    const offset = parts.find((p) => p.type === 'timeZoneName')?.value || '';

    // Extract just the offset part (e.g., "GMT+01:00" -> "+01:00")
    const match = offset.match(/([+-]\d{2}:\d{2})/);
    return match ? match[1] : '+00:00';
  } catch (error) {
    return '+00:00';
  }
}

/**
 * Common timezone options for dropdown
 *
 * Each timezone includes:
 * - value: IANA timezone identifier
 * - label: Human-readable name with abbreviation
 * - getLabel(): Dynamic label with current UTC offset
 */
interface TimezoneOption {
  value: string;
  label: string;
}

const TIMEZONE_BASE: TimezoneOption[] = [
  { value: 'UTC', label: 'UTC (Coordinated Universal Time)' },
  { value: 'Europe/London', label: 'London (GMT/BST)' },
  { value: 'Europe/Paris', label: 'Paris, Berlin, Rome (CET/CEST)' },
  { value: 'Europe/Rome', label: 'Rome (CET/CEST)' },
  { value: 'Europe/Berlin', label: 'Berlin (CET/CEST)' },
  { value: 'Europe/Madrid', label: 'Madrid (CET/CEST)' },
  { value: 'Europe/Amsterdam', label: 'Amsterdam (CET/CEST)' },
  { value: 'Europe/Moscow', label: 'Moscow (MSK)' },
  { value: 'America/New_York', label: 'New York (EST/EDT)' },
  { value: 'America/Chicago', label: 'Chicago (CST/CDT)' },
  { value: 'America/Denver', label: 'Denver (MST/MDT)' },
  { value: 'America/Los_Angeles', label: 'Los Angeles (PST/PDT)' },
  { value: 'America/Sao_Paulo', label: 'São Paulo (BRT)' },
  { value: 'Asia/Tokyo', label: 'Tokyo (JST)' },
  { value: 'Asia/Shanghai', label: 'Shanghai, Beijing (CST)' },
  { value: 'Asia/Singapore', label: 'Singapore (SGT)' },
  { value: 'Asia/Dubai', label: 'Dubai (GST)' },
  { value: 'Asia/Kolkata', label: 'Mumbai, Delhi (IST)' },
  { value: 'Australia/Sydney', label: 'Sydney (AEST/AEDT)' },
  { value: 'Pacific/Auckland', label: 'Auckland (NZST/NZDT)' },
];

/**
 * Get common timezone options with current UTC offset
 *
 * Returns dynamically computed labels that include the current UTC offset,
 * which changes based on DST. e.g., "New York (EST/EDT) UTC-05:00"
 */
export function getTimezoneOptions(): Array<{ value: string; label: string }> {
  return TIMEZONE_BASE.map((tz) => {
    const offset = getTimezoneOffset(tz.value);
    const offsetLabel = offset === '+00:00' ? 'UTC' : `UTC${offset}`;
    return {
      value: tz.value,
      label: `${tz.label} ${offsetLabel}`,
    };
  });
}

/**
 * Common timezone options for dropdown
 * @deprecated Use getTimezoneOptions() for dynamic offset display
 */
export const COMMON_TIMEZONES = TIMEZONE_BASE;

/**
 * Create a default timezone context (for when data is loading)
 */
export function createDefaultContext(): TimezoneContext {
  return {
    userTimezone: null,
    companyTimezone: 'UTC',
  };
}
