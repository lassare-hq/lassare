/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,

  // Output standalone for AWS Amplify SSR support
  output: 'standalone',

  // Environment variables exposed to browser
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000',
    // VAPID public key for Web Push notifications
    // Generate with: npx web-push generate-vapid-keys
    NEXT_PUBLIC_VAPID_PUBLIC_KEY: process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY || '',
    // Cloudflare Turnstile site key for signup captcha (same as marketing site)
    NEXT_PUBLIC_TURNSTILE_SITE_KEY: process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || '1x00000000000000000000AA',
    // Git branch for dev environment indicator (set by Amplify as AWS_BRANCH)
    NEXT_PUBLIC_GIT_BRANCH: process.env.AWS_BRANCH || process.env.GITHUB_REF_NAME || 'local',
  },

  // Allow images from CDN
  images: {
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'assets-dev.lassare.com',
        pathname: '/**',
      },
      {
        protocol: 'https',
        hostname: 'assets.lassare.com',
        pathname: '/**',
      },
    ],
  },

  // Transpile Ant Design for proper CSS handling
  transpilePackages: ['antd'],

  // Experimental features
  experimental: {
    // Enable modern bundling
    optimizePackageImports: ['antd', '@ant-design/icons'],
  },

  // TypeScript configuration
  typescript: {
    // Temporarily ignore TypeScript errors for deployment
    // TODO: Fix TypeScript errors and re-enable strict checking
    ignoreBuildErrors: true,
  },
}

module.exports = nextConfig
