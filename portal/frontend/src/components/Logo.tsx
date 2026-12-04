/**
 * Lassare Logo Component
 *
 * Reusable component for displaying Lassare wordmark from CDN.
 *
 * Usage:
 * - Sidebar: variant="black", height={32}
 * - Auth pages: variant="black", height={40-48}
 * - Dark backgrounds: variant="white"
 */

import React from 'react';
import Image from 'next/image';

interface LogoProps {
  /**
   * Wordmark variant
   * - black: Black wordmark for light backgrounds (default)
   * - white: White wordmark for dark backgrounds
   * - primary: Legacy blue gradient (deprecated)
   */
  variant?: 'primary' | 'white' | 'black';

  /**
   * Height in pixels
   * Minimum: 24px
   * Recommended: 32px (sidebar), 40-48px (auth pages)
   */
  height?: number;

  /**
   * Optional className for additional styling
   */
  className?: string;

  /**
   * Optional click handler
   */
  onClick?: () => void;
}

const CDN_BASE = process.env.NEXT_PUBLIC_CDN_BASE_URL || 'https://assets-dev.lassare.com';

const VARIANT_URLS = {
  primary: `${CDN_BASE}/logos/lassare-wordmark-nopadding-1200w.png`,
  white: `${CDN_BASE}/logos/lassare-wordmark-white-nopadding-1200w.png`,
  black: `${CDN_BASE}/logos/lassare-wordmark-black-nopadding-1200w.png`,
};

export const Logo: React.FC<LogoProps> = ({
  variant = 'black',
  height = 32,
  className,
  onClick,
}) => {
  // Calculate width based on aspect ratio (305:64 from assets/README.md)
  const width = Math.round((height * 305) / 64);

  return (
    <Image
      src={VARIANT_URLS[variant]}
      alt="Lassare"
      width={width}
      height={height}
      priority
      className={className}
      onClick={onClick}
      style={{
        cursor: onClick ? 'pointer' : 'default',
        width: 'auto',
        height: `${height}px`,
        maxWidth: '100%',
        objectFit: 'contain',
      }}
    />
  );
};

/**
 * Icon variant (for favicons, loading states, etc.)
 * Square colon icon with or without background
 */
interface IconProps {
  /**
   * Icon variant
   * - gradient: Deep Blue gradient background with white colon (default)
   * - mark: Just the colon, no background (for flexible contexts)
   */
  variant?: 'gradient' | 'mark';

  /**
   * Size in pixels (width = height for square icon)
   * Minimum: 16px
   * Recommended: 32px (small), 64px (medium), 128px (large)
   */
  size?: number;

  /**
   * Optional className for additional styling
   */
  className?: string;
}

const ICON_VARIANT_URLS = {
  gradient: (size: number) => `${CDN_BASE}/icons/lassare-icon-${size}x${size}.png`,
  mark: (size: number) => `${CDN_BASE}/icons/lassare-mark-${size}x${size}.png`,
};

// Available CDN sizes: 16, 32, 64, 128, 256, 512
const AVAILABLE_SIZES = [16, 32, 64, 128, 256, 512];

function getNearestSize(requestedSize: number): number {
  // Find the smallest available size that's >= requested size
  const exactOrLarger = AVAILABLE_SIZES.find(s => s >= requestedSize);
  if (exactOrLarger) return exactOrLarger;

  // If requested size is larger than 512, use 512 (largest available)
  return 512;
}

export const Icon: React.FC<IconProps> = ({
  variant = 'gradient',
  size = 32,
  className,
}) => {
  const cdnSize = getNearestSize(size);
  const url = ICON_VARIANT_URLS[variant](cdnSize);

  return (
    <Image
      src={url}
      alt="Lassare"
      width={size}
      height={size}
      className={className}
      style={{
        width: `${size}px`,
        height: `${size}px`,
        objectFit: 'contain',
      }}
    />
  );
};
