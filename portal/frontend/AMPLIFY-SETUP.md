# AWS Amplify Setup Guide for Lassare Portal

This guide will help you set up AWS Amplify hosting for the Lassare Portal frontend.

## Prerequisites

- AWS Console access with Amplify permissions
- GitHub repository access

## What's Already Done

✅ Cognito User Pool configured
✅ Environment variables identified
✅ Build configuration (amplify.yml) created
✅ Frontend code ready for deployment

## Manual Steps (AWS Console)

### Step 1: Create Amplify App

1. Go to AWS Amplify Console: https://console.aws.amazon.com/amplify/home?region=us-east-1
2. Click **"New app"** → **"Host web app"**
3. Choose **GitHub** as the source
4. **Authorize** Amplify to access your GitHub account (one-time OAuth)
5. Select repository: **`lassare-hq/lassare`**
6. Select branch: **`main`**
7. Click **Next**

### Step 2: Configure Build Settings

**App name:** `lassare-portal-dev`

**Build and test settings:**
- Amplify will auto-detect `amplify.yml` at the repository root ✅
- The `amplify.yml` includes monorepo configuration with `applications` key
- **Leave "monorepo app root" BLANK** (already specified in amplify.yml)
- Leave other defaults

**Environment variables:**
Add these environment variables:

```
AMPLIFY_MONOREPO_APP_ROOT=portal/frontend
NEXT_PUBLIC_API_URL=https://portal-api-dev.lassare.com
NEXT_PUBLIC_COGNITO_REGION=us-east-1
NEXT_PUBLIC_COGNITO_USER_POOL_ID=us-east-1_XXXXXXXXX
NEXT_PUBLIC_COGNITO_USER_POOL_CLIENT_ID=YOUR_COGNITO_CLIENT_ID
NEXT_PUBLIC_TURNSTILE_SITE_KEY=YOUR_TURNSTILE_SITE_KEY
```

**Important:** The `AMPLIFY_MONOREPO_APP_ROOT` variable is mandatory when using monorepo configuration.

Click **Next**

### Step 3: Review and Create

- Review all settings
- Click **"Save and deploy"**
- **Wait for the app to be created** (this will give you the App ID)

### Step 4: Get the App ID

After creation, you'll see the App ID in the URL:
```
https://console.aws.amazon.com/amplify/home?region=us-east-1#/d3x1y2z3a4b5c6
                                                                    ^^^^^^^^^^^^^^
                                                                    This is your App ID
```

Copy the App ID (it will look like: `d3x1y2z3a4b5c6`)

### Step 5: Configure Advanced Settings (After App Created)

After the app is created and deployed, configure these settings:

**Build settings:**
1. In the Amplify Console, go to your app
2. Click **App settings** → **Build settings** (left sidebar)
3. Edit the build image settings
4. Set Node.js version: `20` (Amplify no longer supports Node 18)

**Rewrites and redirects:**
1. In the Amplify Console, go to your app
2. Click **App settings** → **Rewrites and redirects** (left sidebar)
3. Click **Edit** or **Add rule**
4. Add this rule for Next.js SPA routing:
   - Source address: `/<*>`
   - Target address: `/index.html`
   - Type: `404 (Rewrite)`
5. Click **Save**

This ensures client-side routing works correctly when users refresh pages or navigate directly to routes.

## Automated Steps (Run After Manual Setup)

Once you have the App ID, run this script:

```bash
cd portal/frontend
./setup-amplify.sh <YOUR_APP_ID>
```

This will:
1. Verify the Amplify app exists
2. Set the `AMPLIFY_APP_ID` GitHub secret automatically
3. Enable CI/CD deployments

## Verification

1. Check GitHub Actions: https://github.com/lassare-hq/lassare/actions
2. The next push to `main` should trigger a deployment
3. Monitor deployment in Amplify Console

## Configuration Summary

Here are all the values for reference:

| Setting | Value |
|---------|-------|
| **App Name** | `lassare-portal-dev` |
| **Repository** | `lassare-hq/lassare` |
| **Branch** | `main` |
| **Build config** | `amplify.yml` (repository root) |
| **Monorepo root** | `portal/frontend` (set via env var) |
| **API URL** | `https://portal-api-dev.lassare.com` |
| **Cognito Pool ID** | `us-east-1_XXXXXXXXX` |
| **Cognito Client ID** | `YOUR_COGNITO_CLIENT_ID` |

## Troubleshooting

**"Monorepo spec provided without 'applications' key" error:**
- Ensure `amplify.yml` is at the repository root (not in a subdirectory)
- Set `AMPLIFY_MONOREPO_APP_ROOT=portal/frontend` as an environment variable
- Leave "monorepo app root" field BLANK in the Amplify console (use env var instead)
- The monorepo configuration is handled by the `applications` key in amplify.yml

**Build fails with "Module not found":**
- Verify environment variables are set
- Check that amplify.yml correctly specifies `appRoot: portal/frontend`

**Deployment doesn't trigger from GitHub:**
- Check that `AMPLIFY_APP_ID` secret is set in GitHub
- Verify the workflow has permission to trigger deployments

**404 on page refresh:**
- Add the SPA rewrite rule in Amplify settings (Step 5)

## Next Steps After Setup

1. Test the deployed app at the Amplify-provided URL
2. Configure custom domain (optional): `portal-dev.lassare.com`
3. Set up branch deployments for staging/production environments
