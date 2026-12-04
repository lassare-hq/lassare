#!/bin/bash
set -e

# AWS Amplify Setup Script for Lassare Portal
# This script configures GitHub secrets after you create the Amplify app manually

echo "=== Lassare Portal Amplify Setup ==="
echo ""

# Check if AMPLIFY_APP_ID is provided
if [ -z "$1" ]; then
  echo "Usage: $0 <AMPLIFY_APP_ID>"
  echo "Example: $0 d3x1y2z3a4b5c6"
  echo ""
  echo "Get your App ID from the AWS Amplify Console after creating the app."
  exit 1
fi

AMPLIFY_APP_ID="$1"

echo "✓ Amplify App ID: $AMPLIFY_APP_ID"
echo ""

# Verify the app exists
echo "Verifying Amplify app exists..."
APP_NAME=$(aws amplify get-app \
  --app-id "$AMPLIFY_APP_ID" \
  --region us-east-1 \
  --query 'app.name' \
  --output text 2>&1)

if [ $? -ne 0 ]; then
  echo "✗ Error: Could not find Amplify app with ID: $AMPLIFY_APP_ID"
  echo "Please check the App ID and try again."
  exit 1
fi

echo "✓ Found Amplify app: $APP_NAME"
echo ""

# Set GitHub secret
echo "Setting GitHub secret AMPLIFY_APP_ID..."
gh secret set AMPLIFY_APP_ID --body "$AMPLIFY_APP_ID"

if [ $? -eq 0 ]; then
  echo "✓ GitHub secret set successfully"
else
  echo "✗ Failed to set GitHub secret"
  echo "You can set it manually at: https://github.com/lassare-hq/lassare/settings/secrets/actions"
  exit 1
fi

echo ""
echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "1. Trigger a deployment by pushing to main or manually in GitHub Actions"
echo "2. Monitor deployment at: https://console.aws.amazon.com/amplify/home?region=us-east-1#/$AMPLIFY_APP_ID"
echo ""
