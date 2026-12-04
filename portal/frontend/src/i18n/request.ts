import { getRequestConfig } from 'next-intl/server';
import { defaultLocale, locales, type Locale } from './config';

/**
 * Get internationalization configuration for each request
 *
 * This function is called by next-intl for each request to determine
 * which locale to use and load the appropriate messages.
 */
export default getRequestConfig(async ({ locale }) => {
  // Validate that the incoming locale is valid
  const validatedLocale = locales.includes(locale as Locale) ? (locale as Locale) : defaultLocale;

  return {
    locale: validatedLocale,
    messages: (await import(`./messages/${validatedLocale}.json`)).default,
  };
});
