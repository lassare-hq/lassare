# Microsoft Teams Notifications Guide

**Last Updated**: 2026-03-06
**Status**: Unfinished

---

!!! warning "Unfinished"
    Microsoft Teams support was built but never tested end to end before Lassare was retired. See `docs/self-hosting/teams-app.md` for what exists and how to set it up.

---

**Policy-based routing with Microsoft Teams integration**

---

## Overview

Lassare Gateway integrates with Microsoft Teams, allowing you to:
- Configure Teams channels for approvers in the Approver Directory
- Send approval requests via Adaptive Cards
- Approve or reject requests with a single click
- Add rejection comments via Task Module dialog
- Get real-time notifications in Teams desktop and mobile apps

## How It Works

1. **Configure Teams Tenant** in Portal's Company Settings
2. **Add Approvers** with Teams user or channel destinations
3. **Create Policies** that reference these approvers
4. **Use `policy_id`** in your SDK calls - Lassare routes to configured Teams channels automatically

---

## Prerequisites

Before setting up Teams integration, you need:

1. **Microsoft 365 Enterprise subscription** (E1, E3, E5, or Business Premium)
2. **Azure AD tenant administrator** access (for initial app setup)
3. **Lassare Portal admin** access

---

## Setup

### Step 1: Create Azure Bot Registration

1. Go to [Azure Portal](https://portal.azure.com)
2. Navigate to **Azure Bot Services** → **Create**
3. Configure the bot:
   - **Bot handle**: `lassare-approvals` (or your preferred name)
   - **Subscription**: Select your Azure subscription
   - **Resource group**: Create new or use existing
   - **Pricing tier**: Standard (recommended)
   - **Microsoft App ID**: Create new

4. After creation, go to **Configuration**:
   - Note the **Microsoft App ID** (you'll need this)
   - Click **Manage** next to Microsoft App ID
   - Create a **Client Secret** and save it securely

5. Configure the **Messaging endpoint**:
   ```
   https://api.lassare.com/v1/teams/events
   ```

6. Go to **Channels** → Add **Microsoft Teams** channel

### Step 2: Configure API Permissions

In Azure Portal → **App Registrations** → Your bot app:

1. Go to **API Permissions** → **Add a permission**
2. Select **Microsoft Graph** → **Application permissions**
3. Add these permissions:
   - `Chat.ReadWrite.All` (for DMs)
   - `ChannelMessage.Send` (for channel posts)
   - `User.Read.All` (for user lookup)
4. Click **Grant admin consent**

### Step 3: Connect Teams to Lassare Portal

1. Log into [Lassare Portal](https://portal.lassare.com)
2. Navigate to **Settings** → **Company Settings**
3. Find the **Microsoft Teams** section
4. Enter your configuration:
   - **Tenant ID**: Your Azure AD tenant ID (from Azure Portal → Azure Active Directory → Overview)
   - **Tenant Name**: Your organization name (e.g., "Acme Corp")
5. Click **Save**
6. Click **Test Connection** to verify

### Step 4: Configure Approvers with Teams Channels

1. Navigate to **Approvers** → **Add Approver**
2. Enter approver details:
   - **Name**: "Jane Doe"
   - **Channel Type**: Select "Microsoft Teams User" or "Microsoft Teams Channel"
   - **Teams ID**: Enter the user's Azure AD Object ID or channel ID
3. Save approver

### Step 5: Create Policy with Teams Approvers

1. Navigate to **Projects** → Select project → **Policies**
2. Click **Create Policy**
3. Select approvers (those with Teams configured will use Teams)
4. Save and copy `policy_id`

---

## Quick Start Examples

### Python SDK

```python
from lassare import LassareClient, PauseRequest, Urgency

client = LassareClient(api_key="lsk_your_api_key")

# Policy "pol_production_deploys" has Teams approvers configured
response = client.pause_for_human(
    PauseRequest(
        project_id='proj_deploy_123',
        policy_id='pol_production_deploys',  # Routes to Teams via policy
        payload={'version': '2.5.0', 'environment': 'production'},
        title='Approve Production Deployment',
        description='Deploy v2.5.0 to production',
        urgency=Urgency.CRITICAL  # Override policy default for this deploy
    )
)

print(f"Request ID: {response.request_id}")
# Teams notification sent automatically to approvers in policy
```

### JavaScript SDK

```typescript
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

// Policy "pol_budget_changes" has Teams approvers configured
const response = await client.pauseForHuman({
  projectId: 'proj_approval_123',
  policyId: 'pol_budget_changes',  // Routes to Teams via policy
  payload: { amount: 50000, quarter: 'Q4' },
  title: 'Approve Budget Change',
  description: 'Increase Q4 budget by $50k',
  // urgency uses policy default
});

console.log(`Request ID: ${response.requestId}`);
// Teams notification sent automatically to approvers in policy
```

---

## Teams Adaptive Card Format

When your request is sent to Teams, users see an Adaptive Card:

```
┌─────────────────────────────────────────────────┐
│  🔴 Critical Priority                            │
│                                                  │
│  Approve Production Deployment                   │
│  Deploy v2.5.0 to production                    │
│                                                  │
│  Request ID: req_abc123                          │
│  Created: Jan 14, 2025 at 11:00 AM PST          │
│  Expires: Jan 14, 2025 at 11:15 AM PST          │
│  Urgency: critical                               │
│                                                  │
│  ┌─────────────┐  ┌─────────────┐               │
│  │   Approve   │  │   Reject    │               │
│  └─────────────┘  └─────────────┘               │
└─────────────────────────────────────────────────┘
```

### Interactive Buttons

- **Approve Button**: Click once to instantly approve
- **Reject Button**: Opens a Task Module dialog for entering rejection reason
- **Visual Feedback**: Card updates immediately after decision

---

## Approval Flow

### Approving a Request

1. User clicks "Approve" button
2. Request is immediately approved
3. Card updates to show decision:

```
┌─────────────────────────────────────────────────┐
│  ✅ Approved                                     │
│                                                  │
│  Approve Production Deployment                   │
│                                                  │
│  Request ID: req_abc123                          │
│  Decided by: jane.doe@company.com                │
│  Decided at: Jan 14, 2025 at 11:02 AM PST       │
└─────────────────────────────────────────────────┘
```

### Rejecting a Request

1. User clicks "Reject" button
2. Task Module dialog opens for rejection comment
3. User enters reason and confirms
4. Card updates to show decision:

```
┌─────────────────────────────────────────────────┐
│  ❌ Rejected                                     │
│                                                  │
│  Approve Production Deployment                   │
│                                                  │
│  Request ID: req_abc123                          │
│  Reason: This needs security review first        │
│  Decided by: jane.doe@company.com                │
│  Decided at: Jan 14, 2025 at 11:02 AM PST       │
└─────────────────────────────────────────────────┘
```

---

## Channel Types

### Teams Direct Messages (Recommended)

Send to a specific user's DM for best notification experience:

**How to get user ID (Azure AD Object ID):**
1. Azure Portal → Azure Active Directory → Users
2. Search for the user
3. Copy the "Object ID" (GUID format)

**Benefits:**
- Push notifications on mobile and desktop
- Private and focused
- Best for individual approvals

### Teams Channels

Post to a channel for team visibility:

**How to get channel ID:**
1. In Teams, right-click the channel
2. Click "Get link to channel"
3. The channel ID is in the URL (format: `19:xxx@thread.tacv2`)

**Note:** You also need the Team ID (parent team). The full format is `team_id:channel_id`.

**Benefits:**
- Team visibility
- Multiple approvers can see the request
- Audit trail in channel history

---

## Urgency Indicators

Teams Adaptive Cards display urgency with visual indicators:

| Urgency | Indicator | Default Timeout |
|---------|-----------|-----------------|
| Critical | 🔴 Red | 15 minutes |
| Standard | ⚪ White | 2.5 hours |
| Extended | 🟢 Green | 48 hours |

```python
# Critical - for production deployments
response = client.pause_for_human(
    PauseRequest(
        policy_id='pol_deploy',
        urgency=Urgency.CRITICAL,
        ...
    )
)

# Standard - for routine approvals
response = client.pause_for_human(
    PauseRequest(
        policy_id='pol_deploy',
        urgency=Urgency.STANDARD,
        ...
    )
)

# Extended - for strategic decisions
response = client.pause_for_human(
    PauseRequest(
        policy_id='pol_deploy',
        urgency=Urgency.EXTENDED,
        ...
    )
)
```

---

## Features

### Adaptive Cards

Teams uses Adaptive Cards which provide:
- Rich formatting with headers, descriptions, and metadata
- Interactive buttons that update the card in-place
- Consistent look across desktop, web, and mobile
- Accessibility support

### Task Module for Rejection Comments

When rejecting, a Task Module dialog provides:
- Clean, focused input experience
- Character limit enforcement (500 characters)
- Cancel option if user changes their mind
- Required field validation

### First Response Wins

If multiple users try to approve/reject simultaneously:
- First click wins
- Second user sees: "⚠️ This request was already decided"
- Prevents conflicting decisions

### Automatic Card Updates

When a decision is made:
- Adaptive Card updates in real-time
- Buttons are removed
- Decision status and timestamp shown
- Request ID remains visible for reference

---

## Troubleshooting

### Message Not Appearing

**Check:**
1. Azure Bot is properly configured with messaging endpoint
2. Teams channel is added to the bot
3. API permissions are granted with admin consent
4. Tenant ID is correct in Portal settings

### "Teams not configured" Error

**Solution:** Verify your Teams tenant configuration in Portal → Settings → Company Settings → Microsoft Teams.

### Buttons Don't Respond

**Check:**
1. Bot Framework messaging endpoint is reachable
2. JWT token validation is working
3. Request hasn't expired

### Permission Denied Errors

**Check:**
1. All required Graph API permissions are granted
2. Admin consent is provided
3. App is allowed in your tenant's Teams app policies

---

## Comparison: Teams vs Slack

| Feature | Teams | Slack |
|---------|-------|-------|
| Message Format | Adaptive Cards | Block Kit |
| Rejection Comments | Task Module (modal) | Inline input field |
| User ID Format | Azure AD Object ID (GUID) | Slack User ID (U...) |
| Channel ID Format | team_id:channel_id | Channel ID (C...) |
| Auth Method | Bot Framework + Graph API | Slack OAuth |

Both channels support:
- ✅ One-click approve/reject
- ✅ Real-time card updates
- ✅ Mobile and desktop notifications
- ✅ First-response-wins conflict resolution

---

## Best Practices

1. **Use DMs for individual approvals**: Better notification delivery and privacy
2. **Use channels for team decisions**: Better visibility and audit trail
3. **Set appropriate urgency**: Critical for production changes, extended for strategic decisions
4. **Provide context in description**: Help approvers make informed decisions
5. **Test connection first**: Use Portal's "Test Connection" button before going live

---

## Next Steps

- [Slack Notifications Guide](./slack-notifications.md)
- [Email Notifications Guide](./email-notifications.md)
- [API Reference](../api/reference.md)
- [Policy Configuration](./policy-configuration.md)
