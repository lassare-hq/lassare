/**
 * Browser Push Notifications Utility
 *
 * Handles browser notification permission requests and display.
 * Part of Phase 43: Notification Bell Optimization.
 */

// Storage keys
const STORAGE_KEY_PERMISSION = 'lassare_notification_permission';
const STORAGE_KEY_SUBSCRIPTION = 'lassare_push_subscription';

// Notification icon path
const NOTIFICATION_ICON = '/icons/lassare-icon-192.png';

/**
 * Check if browser supports notifications
 */
export function isNotificationSupported(): boolean {
  return typeof window !== 'undefined' && 'Notification' in window;
}

/**
 * Check if browser supports Push API (for subscription)
 */
export function isPushSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    'PushManager' in window &&
    'serviceWorker' in navigator
  );
}

/**
 * Get current notification permission status
 */
export function getPermissionStatus(): NotificationPermission | 'unsupported' {
  if (!isNotificationSupported()) {
    return 'unsupported';
  }
  return Notification.permission;
}

/**
 * Check if we've already asked for permission this session
 */
export function hasAskedPermission(): boolean {
  if (typeof window === 'undefined') return false;
  return localStorage.getItem(STORAGE_KEY_PERMISSION) !== null;
}

/**
 * Mark that we've asked for permission
 */
function markPermissionAsked(status: NotificationPermission): void {
  if (typeof window === 'undefined') return;
  localStorage.setItem(STORAGE_KEY_PERMISSION, status);
}

/**
 * Request notification permission from the user
 * Should be called after successful login (not signup)
 *
 * @returns The permission status after request
 */
export async function requestNotificationPermission(): Promise<NotificationPermission | 'unsupported'> {
  if (!isNotificationSupported()) {
    return 'unsupported';
  }

  // Already have permission
  if (Notification.permission === 'granted') {
    markPermissionAsked('granted');
    return 'granted';
  }

  // Already denied - don't ask again
  if (Notification.permission === 'denied') {
    markPermissionAsked('denied');
    return 'denied';
  }

  // Request permission
  try {
    const permission = await Notification.requestPermission();
    markPermissionAsked(permission);
    return permission;
  } catch (error) {
    console.error('Failed to request notification permission:', error);
    return 'denied';
  }
}

/**
 * Show a browser notification
 *
 * @param title - Notification title
 * @param options - Notification options (body, icon, tag, data)
 * @returns The Notification object or null if not supported/permitted
 */
export function showNotification(
  title: string,
  options: {
    body?: string;
    icon?: string;
    tag?: string;
    data?: {
      url?: string;
      notificationId?: string;
    };
    requireInteraction?: boolean;
  } = {}
): Notification | null {
  if (!isNotificationSupported()) {
    return null;
  }

  if (Notification.permission !== 'granted') {
    return null;
  }

  const notification = new Notification(title, {
    body: options.body,
    icon: options.icon || NOTIFICATION_ICON,
    tag: options.tag,
    data: options.data,
    requireInteraction: options.requireInteraction ?? false,
  });

  // Handle click - focus window and navigate to URL if provided
  notification.onclick = (event) => {
    event.preventDefault();

    // Focus the window
    window.focus();

    // Navigate to URL if provided
    if (options.data?.url) {
      window.location.href = options.data.url;
    }

    // Close the notification
    notification.close();
  };

  return notification;
}

/**
 * Convert a URL-safe base64 string to a Uint8Array
 * Required for VAPID public key conversion
 */
function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');

  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);

  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

/**
 * Subscribe to push notifications
 * Requires service worker to be registered
 *
 * @param vapidPublicKey - VAPID public key from environment
 * @returns PushSubscription object or null if failed
 */
export async function subscribeToPush(
  vapidPublicKey: string
): Promise<PushSubscription | null> {
  if (!isPushSupported()) {
    console.warn('Push notifications not supported');
    return null;
  }

  try {
    const registration = await navigator.serviceWorker.ready;

    // Check for existing subscription
    const existingSubscription = await registration.pushManager.getSubscription();
    if (existingSubscription) {
      return existingSubscription;
    }

    // Subscribe with VAPID key
    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
    });

    // Store subscription locally for reference
    localStorage.setItem(STORAGE_KEY_SUBSCRIPTION, JSON.stringify(subscription));

    return subscription;
  } catch (error) {
    console.error('Failed to subscribe to push notifications:', error);
    return null;
  }
}

/**
 * Unsubscribe from push notifications
 */
export async function unsubscribeFromPush(): Promise<boolean> {
  if (!isPushSupported()) {
    return false;
  }

  try {
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();

    if (subscription) {
      await subscription.unsubscribe();
      localStorage.removeItem(STORAGE_KEY_SUBSCRIPTION);
      return true;
    }

    return false;
  } catch (error) {
    console.error('Failed to unsubscribe from push notifications:', error);
    return false;
  }
}

/**
 * Get the current push subscription
 */
export async function getCurrentSubscription(): Promise<PushSubscription | null> {
  if (!isPushSupported()) {
    return null;
  }

  try {
    const registration = await navigator.serviceWorker.ready;
    return await registration.pushManager.getSubscription();
  } catch (error) {
    console.error('Failed to get push subscription:', error);
    return null;
  }
}

/**
 * Convert PushSubscription to JSON for sending to backend
 */
export function subscriptionToJSON(subscription: PushSubscription): {
  endpoint: string;
  keys: {
    p256dh: string;
    auth: string;
  };
} {
  const json = subscription.toJSON();
  return {
    endpoint: json.endpoint || '',
    keys: {
      p256dh: json.keys?.p256dh || '',
      auth: json.keys?.auth || '',
    },
  };
}
