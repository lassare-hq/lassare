# Portal Infrastructure Scripts

This directory contains automation scripts for setting up and managing the Lassare Customer Portal infrastructure.

## Scripts

### setup-amplify.sh

**Purpose**: Creates and configures AWS Amplify app for hosting the Next.js frontend.

**Prerequisites**:
- AWS CLI installed and configured
- GitHub repository URL for Lassare
- Terraform outputs available (API Gateway URL, Cognito Pool ID, etc.)

**Usage**:
```bash
# Set required environment variables
export ENVIRONMENT=dev  # or prod
export GITHUB_REPO_URL=https://github.com/maurogam/lassare

# Optional: Set GitHub token for automatic repo connection
export GITHUB_TOKEN=ghp_xxxxxxxxxxxxx

# Run the setup script
cd portal/infrastructure/scripts
./setup-amplify.sh
```

**What it does**:
1. Creates AWS Amplify app with name `lassare-portal-{env}`
2. Configures build spec for Next.js 15
3. Sets environment variables from Terraform outputs
4. Creates branch (`main` for prod, environment name for dev)
5. Saves Amplify App ID to `.amplify-app-id-{env}` file

**Output**:
```
================================================
AMPLIFY_APP_ID=d1a2b3c4d5e6f7
================================================

Add this to GitHub Secrets as AMPLIFY_APP_ID
```

## Task T011d: Adding AMPLIFY_APP_ID to GitHub Secrets

After running `setup-amplify.sh`, you need to add the AMPLIFY_APP_ID to GitHub Secrets for CI/CD automation.

### Method 1: Using GitHub CLI (Recommended)

```bash
# The setup script saves the App ID to a file
AMPLIFY_APP_ID=$(cat portal/infrastructure/scripts/.amplify-app-id-dev)

# Add to GitHub Secrets
gh secret set AMPLIFY_APP_ID --body="$AMPLIFY_APP_ID"
```

### Method 2: Using GitHub Web UI

1. Navigate to https://github.com/maurogam/lassare/settings/secrets/actions
2. Click "New repository secret"
3. Name: `AMPLIFY_APP_ID`
4. Value: Paste the App ID from the script output (e.g., `d1a2b3c4d5e6f7`)
5. Click "Add secret"

### Method 3: Per-Environment Secrets (For Multiple Environments)

If you have separate dev and prod environments:

```bash
# Dev environment
AMPLIFY_APP_ID_DEV=$(cat portal/infrastructure/scripts/.amplify-app-id-dev)
gh secret set AMPLIFY_APP_ID_DEV --body="$AMPLIFY_APP_ID_DEV"

# Prod environment
AMPLIFY_APP_ID_PROD=$(cat portal/infrastructure/scripts/.amplify-app-id-prod)
gh secret set AMPLIFY_APP_ID_PROD --body="$AMPLIFY_APP_ID_PROD"
```

Then update `.github/workflows/deploy-portal.yml` to use the environment-specific secret:
```yaml
env:
  AMPLIFY_APP_ID: ${{ secrets.AMPLIFY_APP_ID_DEV }}  # or AMPLIFY_APP_ID_PROD
```

## Verification

After adding the secret, verify it's set correctly:

```bash
# List all secrets (values are hidden)
gh secret list

# You should see:
# AMPLIFY_APP_ID    Updated 2025-01-11
```

Test the deployment workflow:

```bash
# Trigger the workflow manually
gh workflow run deploy-portal.yml

# Monitor the run
gh run list --workflow=deploy-portal.yml --limit=1
```

## Next Steps

After completing T011d (adding AMPLIFY_APP_ID to secrets), the deployment workflow will automatically:

1. Deploy portal backend Lambda functions
2. Build the Next.js frontend
3. Trigger Amplify deployment using the secret App ID
4. Wait for deployment to complete
5. Output the portal URL

**Expected workflow behavior:**
- Push to `main` branch with portal changes → Auto-deploy
- Manual trigger via `gh workflow run deploy-portal.yml`
- Deployment completes in ~5-10 minutes

## T011e: Custom Domain Configuration (Optional)

To configure a custom domain like `portal.lassare.com`:

1. Ensure Route 53 hosted zone exists for `lassare.com`
2. Navigate to AWS Amplify Console:
   ```
   https://console.aws.amazon.com/amplify/home?region=us-east-1#/{AMPLIFY_APP_ID}/settings/customdomains
   ```
3. Click "Add domain"
4. Enter: `portal.lassare.com` (or `portal-dev.lassare.com` for dev)
5. AWS Amplify will automatically:
   - Create ACM certificate
   - Add DNS records to Route 53
   - Configure HTTPS
6. Wait 15-30 minutes for DNS propagation

**Verification:**
```bash
# Check DNS
dig portal-dev.lassare.com

# Should resolve to Amplify CloudFront distribution
```

## Troubleshooting

### Issue: Script fails with "Could not read Terraform outputs"

**Solution**: Run `terraform apply` in `portal/infrastructure/` first to create the infrastructure:
```bash
cd portal/infrastructure
terraform init
terraform apply -var-file=dev.tfvars
```

### Issue: GitHub repository connection fails

**Solution**: Connect manually in Amplify Console or provide GITHUB_TOKEN:
```bash
export GITHUB_TOKEN=ghp_xxxxxxxxxxxxx
./setup-amplify.sh
```

### Issue: Amplify deployment fails with "Build failed"

**Possible causes:**
- Missing environment variables
- Node.js version mismatch
- Build script errors

**Debug steps:**
1. Check Amplify build logs in console
2. Verify environment variables match Terraform outputs
3. Test build locally: `cd portal/frontend && npm run build`

### Issue: GitHub secret not recognized in workflow

**Solution**: Secrets are case-sensitive. Ensure:
- Secret name is exactly `AMPLIFY_APP_ID`
- No extra spaces in the value
- Wait 1-2 minutes for secrets to propagate

## Files

- `setup-amplify.sh` - Main setup script
- `.amplify-app-id-dev` - Saved App ID for dev (git-ignored)
- `.amplify-app-id-prod` - Saved App ID for prod (git-ignored)
- `README.md` - This file

## Related Tasks

- **T011a**: ✅ Create Amplify app setup script (COMPLETE)
- **T011b**: ✅ Configure build settings in amplify.yml (COMPLETE)
- **T011c**: ✅ Set environment variables via script (COMPLETE)
- **T011d**: Add AMPLIFY_APP_ID to GitHub Secrets (Instructions above)
- **T011e**: Configure custom domain (Optional, instructions above)
- **T011f**: ✅ Verify workflow triggers deployment (COMPLETE)

## See Also

- AWS Amplify Documentation: https://docs.aws.amazon.com/amplify/
- Next.js on Amplify: https://docs.amplify.aws/guides/hosting/nextjs/
- GitHub Secrets: https://docs.github.com/en/actions/security-guides/encrypted-secrets
