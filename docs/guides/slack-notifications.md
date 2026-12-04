# Slack Notifications Guide

**Last Updated**: 2026-03-06
**Status**: Current

---

**Policy-based routing with Slack integration**

---

## Overview

Lassare Gateway integrates seamlessly with Slack, allowing you to:
- Configure Slack channels for approvers in the Approver Directory
- Send approval requests via policies (no need to specify channels per-request)
- Approve or reject requests with a single click
- Add rejection comments inline (no modals required)
- Get real-time push notifications on mobile and desktop

## How It Works

1. **Configure Approvers** in Portal's Approver Directory with their Slack channels
2. **Create Policies** that reference these approvers
3. **Use `policy_id`** in your SDK calls - Lassare routes to configured Slack channels automatically

---

## Setup

### 1. Connect Slack to Your Portal

1. Log into Lassare Portal
2. Navigate to **Settings** → **Integrations** → **Slack**
3. Click **Connect Slack Workspace**
4. Authorize the Lassare app in your Slack workspace

### 2. Configure Approvers with Slack Channels

1. Navigate to **Approvers** → **Add Approver**
2. Enter approver details:
   - Name: "Jane Doe"
   - Email: "jane@example.com"
   - Slack Channel: Select from verified channels (DM or channel)
3. Save approver

### 3. Create Policy with Slack Approvers

1. Navigate to **Projects** → Select project → **Policies**
2. Click **Create Policy**
3. Select approvers (those with Slack configured will use Slack)
4. Save and copy `policy_id`

---

## Quick Start Examples

### Python SDK

```python
from lassare import LassareClient, PauseRequest

client = LassareClient(api_key="lsk_your_api_key")

# Policy "pol_production_deploys" has Slack approvers configured
response = client.pause_for_human(
    PauseRequest(
        project_id='proj_deploy_123',
        policy_id='pol_production_deploys',  # Routes to Slack via policy
        payload={'version': '2.5.0', 'environment': 'production'},
        title='Approve Production Deployment',
        description='Deploy v2.5.0 to production',
    )
)

print(f"Request ID: {response.request_id}")
# Slack notification sent automatically to approvers in policy
```

### JavaScript SDK

```typescript
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

// Policy "pol_budget_changes" has Slack approvers configured
const response = await client.pauseForHuman({
  projectId: 'proj_approval_123',
  policyId: 'pol_budget_changes',  // Routes to Slack via policy
  payload: { amount: 50000, quarter: 'Q4' },
  title: 'Approve Budget Change',
  description: 'Increase Q4 budget by $50k',
});

console.log(`Request ID: ${response.requestId}`);
// Slack notification sent automatically to approvers in policy
```

## Slack Message Format

When your request is sent to Slack, users will see:

```
🔴 Critical Priority

Approve Production Deployment
Deploy v2.5.0 to production

Request ID: req_abc123
Created: Nov 5, 2025 at 11:00 AM PST
Expires: Nov 5, 2025 at 11:15 AM PST (in 15 minutes)
Urgency: critical

[Rejection Reason (optional - only needed if rejecting)]
_________________________________

[Approve]  [Reject]
```

### Interactive Buttons

- **Approve Button**: Click once to instantly approve (no additional steps)
- **Reject Button**: Fill in rejection comment first, then click to reject
- **Single Click**: UI updates immediately on first click (no double-clicking needed)

## Approval Flow

### Approving a Request

1. User clicks "Approve" button
2. Request is immediately approved
3. Message updates to show decision:

```
✅ Approved: Approve Production Deployment

Request ID: req_abc123

Decided by mauro
__________________________________________
```

### Rejecting a Request

1. User fills in the "Rejection Reason" field (required)
2. User clicks "Reject" button
3. Request is rejected with the provided comment
4. Message updates to show decision:

```
❌ Rejected: Approve Production Deployment

Request ID: req_abc123

> This needs security review before deployment

Decided by mauro
__________________________________________
```

## Channel Types

### Slack Direct Messages (Recommended)

Send to a specific user's DM for best notification experience:

```python
'assignees': ['slack_user:U09PHL298SK']
```

**Benefits:**
- Push notifications on mobile and desktop
- Private and focused
- Best for individual approvals

**How to get user ID:**
1. Click on user's profile in Slack
2. Click "More" (three dots)
3. Click "Copy member ID"

### Slack Channels

Post to a channel for team visibility:

```python
'assignees': ['slack:C01234ABCDE']
```

**Benefits:**
- Team visibility
- Multiple approvers can see the request
- Audit trail in channel history

**How to get channel ID:**
1. Open channel in Slack
2. Click channel name at top
3. Scroll down to "Channel ID"
4. Click "Copy"

## Urgency Indicators

Slack messages display urgency with visual indicators:

- **Critical** (🔴): 15-minute timeout
  ```python
  'urgency': 'critical'
  ```

- **Standard** (⚪): 2.5-hour timeout
  ```python
  'urgency': 'standard'
  ```

- **Extended** (🟢): 48-hour timeout
  ```python
  'urgency': 'extended'
  ```

## Complete Example

```python
from lassare import LassareClient, PauseRequest, RequestStatus, Urgency

client = LassareClient(api_key="lsk_your_api_key")

with client:
    # Policy "pol_production_deploys" has Slack approvers configured in Portal
    decision = client.pause_for_human(
        PauseRequest(
            project_id="proj_deploy_prod",
            policy_id="pol_production_deploys",
            title="Production Deployment - v3.2.1",
            description="Deploy new authentication service to production",
            urgency=Urgency.CRITICAL,  # Override policy default for this deploy
            payload={
                "service": "auth-service",
                "version": "3.2.1",
                "environment": "production",
                "change_id": "CHG0012345"
            },
            metadata={
                "jira_ticket": "ENG-5678",
                "pr_number": "1234"
            }
        )
    )

    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {decision.decided_by}")
        deploy_to_production()
    elif decision.status == RequestStatus.REJECTED:
        print(f"Rejected: {decision.comment}")
    else:
        print("Request expired without decision")
```

## Checking Request Status

After sending the request, you can check its status:

```python
# Poll for decision
import time

request_id = 'req_abc123'

while True:
    response = requests.get(
        f'https://api.lassare.com/v1/requests/{request_id}',
        headers={'Authorization': f'Bearer {token}'}
    )

    data = response.json()

    if data['status'] in ['approved', 'rejected']:
        print(f"Decision: {data['status']}")
        print(f"Decided by: {data['decidedBy']}")
        if data.get('rejectionComment'):
            print(f"Reason: {data['rejectionComment']}")
        break

    print("Waiting for decision...")
    time.sleep(2)
```

## Features

### Inline Comment Field

Rejection comments are provided via an inline input field that's always visible:
- No modal dialogs required
- Faster UX (no popup delays)
- Comments support up to 500 characters
- Required for rejection, optional for approval

### First Response Wins

If multiple users try to approve/reject simultaneously:
- First click wins
- Second user sees: "⚠️ This request was already decided by @username"
- Prevents conflicting decisions

### Automatic Message Updates

When a decision is made:
- Slack message updates in real-time
- Buttons are disabled
- Decision status and timestamp shown
- Request ID remains visible for reference

## Rate Limits

Slack API enforces the following limits:
- **20 messages per minute** per workspace
- Excess messages are queued automatically
- No messages are dropped

## Troubleshooting

### Message Not Appearing

**Check:**
1. User ID or channel ID is correct
2. Slack workspace is connected to Lassare
3. Bot is invited to channel (for channel notifications)

**Get user ID:**
```bash
# In Slack: Click profile → More → Copy member ID
```

### "Rejection reason is required" Error

**Solution:** Fill in the rejection comment field before clicking Reject button.

### Buttons Don't Respond

**Check:**
1. Slack app is properly configured
2. Interactive components are enabled
3. Request hasn't expired

### Comment Shows "+" Instead of Spaces

**Fixed:** This was a bug in earlier versions. Ensure you're using the latest version.

## Best Practices

1. **Use DMs for individual approvals**: Better notification delivery
2. **Use channels for team decisions**: Better visibility and audit trail
3. **Set appropriate urgency**: Critical for production changes, extended for strategic decisions
4. **Provide context in description**: Help approvers make informed decisions
5. **Include metadata**: Reference tickets, PRs, or change IDs for traceability

## SDK Support

### Python SDK

```python
from lassare import LassareClient

client = LassareClient(api_key='YOUR_API_KEY')

# Send to Slack
request = client.pause(
    project_id='proj_deploy_123',
    title='Approve Deployment',
    description='Deploy v2.5.0 to production',
    assignees=['slack_user:U09PHL298SK'],
    urgency='critical'
)

print(f"Request ID: {request.request_id}")
```

### JavaScript SDK

```javascript
const { LassareClient } = require('@lassare/sdk');

const client = new LassareClient({ apiKey: 'YOUR_API_KEY' });

// Send to Slack
const request = await client.pause({
  projectId: 'proj_deploy_123',
  title: 'Approve Deployment',
  description: 'Deploy v2.5.0 to production',
  assignees: ['slack_user:U09PHL298SK'],
  urgency: 'critical'
});

console.log(`Request ID: ${request.requestId}`);
```

## Next Steps

- [Email Notifications Guide](./email-notifications.md)
- [API Reference](../api/reference.md)
- [Webhook Integration](./webhooks.md)
