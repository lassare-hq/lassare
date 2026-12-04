# Lassare Teams App Package

This directory contains the Microsoft Teams app manifest and assets for the Lassare Approvals bot.

## Files

- `manifest.json` - Teams app manifest (template with placeholders)
- `color.png` - 192x192 color icon (required)
- `outline.png` - 32x32 outline icon (required)

## Building the App Package

The Portal automatically builds the ZIP package with the correct App ID substituted.

### Manual Build (for testing)

1. Replace `{{MICROSOFT_APP_ID}}` in manifest.json with your Azure Bot's App ID
2. Ensure icons are present (color.png: 192x192, outline.png: 32x32)
3. Create ZIP: `zip -j lassare-approvals.zip manifest.json color.png outline.png`

## Installation

### Sideload (Dev/Testing)

1. In Teams, go to Apps → Manage your apps → Upload a custom app
2. Select the ZIP file
3. Click "Add" to install for yourself, or "Add to a team"

### Org App Catalog (Production)

1. Teams Admin Center → Teams apps → Manage apps
2. Upload the ZIP file
3. Users can then install from "Built for your org" section

## Icon Requirements

### color.png (192x192)
- Full color app icon
- Used in Teams app store and chat headers
- PNG format, transparent background recommended

### outline.png (32x32)
- Single color (transparent + white only)
- Used in Teams activity bar and message extensions
- Must be exactly 32x32 pixels

## Manifest Placeholders

| Placeholder | Description | Source |
|-------------|-------------|--------|
| `{{MICROSOFT_APP_ID}}` | Azure Bot's Microsoft App ID | Azure Portal → Bot registration |

## Related Files

- Bot event handler: `src/lambdas/teams_events.py`
- Teams connector: `src/connectors/teams.py`
- Portal download endpoint: `portal/backend/src/api/integrations.py`
