# Policy Configuration Guide

**Last Updated**: 2026-03-06
**Status**: Current

---

**Configure approver workflows in the Approver Directory**

---

## Overview

Policies define **who** gets notified, **how** they're notified (Slack/Email), and **when** requests escalate or expire. Instead of specifying approvers in each API call, you configure policies once in the Portal and reference them by `policy_id`.

### Benefits of Policy-Based Routing

✅ **Centralized Management**: Update approvers in one place, not in code
✅ **Flexible Routing**: Different policies for different scenarios
✅ **Team Collaboration**: Non-developers can manage approval workflows
✅ **Audit Trail**: Track who changed approval configurations
✅ **Environment Consistency**: Same code works across dev/staging/prod with different policies

---

## Core Concepts

### 1. Approvers

**Approvers** are people who can approve/reject requests. Configure them once in the **Approver Directory**.

**Each approver has**:
- Name and identifier
- Notification channel: **Email**, **Slack**, or **Webhook**
- Verification status

**Approver Types**:
1. **Email Approvers**: Human approvers receive email notifications with approval links
2. **Slack Approvers**: Human approvers receive Slack DMs or channel messages with interactive buttons
3. **Webhook Approvers**: External systems (ServiceNow, Jira, etc.) receive webhooks for automated approval

**Example approvers**:
- Jane Doe (jane@example.com) → Email
- Engineering Team → Slack channel `#engineering`
- Finance Lead → Slack DM
- ServiceNow Workflow → Webhook `https://servicenow.example.com/lassare`

### 2. Policies

**Policies** define which approvers to notify for a specific type of request.

**Each policy has**:
- Name and description
- List of approvers (from Approver Directory)
- Default urgency level (see [Urgency Timing](#urgency-timing) below)
- Reminder toggle (enabled by default)
- Escalation approvers (optional)

**Example policies**:
- `pol_production_deploys` → CTO + Lead Engineer (Slack)
- `pol_high_value_transactions` → CFO (Email, critical urgency)
- `pol_data_deletion` → Security Team + Compliance Officer
- `pol_routine_changes` → Team Lead (standard urgency)

### 3. Projects

**Projects** group related resources and policies. API calls are scoped to a project via `project_id`.

---

## Approver Type Rules

When configuring policies, these rules ensure consistent behavior:

### Person vs System Approvers

Policies must use **one type of approver**, not both:

| Policy Type | Approvers | Behavior |
|-------------|-----------|----------|
| **Person Policy** | 1+ Email/Slack approvers | All notified, first response wins |
| **System Policy** | Exactly 1 Webhook approver | Webhook receives request, sends decision back |

**Why?** Person and System approvers have different delivery patterns:
- **Person**: Reminders at 50%, may not respond immediately
- **System**: 4 retry attempts (0s, 5s, 15s, 45s), no reminders

Mixing them would create confusing escalation timing.

### System Policies Require Escalation

**Policies with Webhook approvers MUST have escalation configured.**

If your webhook integration fails (network outage, service unavailable), escalation ensures a human is notified. The Portal will show an error if you try to save a System policy without escalation.

### Escalation Targets Must Be Person Approvers

**Escalation approvers can only be Email or Slack (Person) approvers.**

When escalation triggers, it goes to humans. You cannot configure a webhook as an escalation target - if your primary webhook fails, escalation to another webhook would likely fail too.

**Valid configurations**:
```
✅ Person Policy:    [Email/Slack approvers] → Escalation: [Email/Slack] (optional)
✅ System Policy:    [Webhook approver] → Escalation: [Email/Slack] (required)
❌ System Policy:    [Webhook approver] → Escalation: [Webhook] (not allowed)
❌ Mixed Policy:     [Email + Webhook] (not allowed)
```

**Learn more**: See [Webhook Approvers Guide](system-approvers.md) for detailed System Approver behavior.

---

## Urgency Timing

Each urgency level defines a timeout window with automatic reminder and escalation notifications:

| Urgency | Expiry | Reminder | Escalation |
|---------|--------|----------|------------|
| `critical` | 15 min | None | 7.5 min (50%) |
| `standard` | 2.5 hrs | 75 min (50%) | 2 hrs (80%) |
| `extended` | 48 hrs | 24 hrs (50%) | 38 hrs (80%) |

**Standard/Extended urgency timeline**:

```
Request Created ─────────────────────────────────────────▶ Expiry
       │                    │                │              │
       0%                  50%              80%           100%
       │                    │                │              │
    Created             Reminder        Escalation       Expired
```

**Critical urgency timeline** (no reminder, escalation at 50%):

```
Request Created ─────────────────────────────────────────▶ Expiry
       │                    │                               │
       0%                  50%                            100%
       │                    │                               │
    Created             Escalation                       Expired
```

- **Critical urgency**: No reminder (window too short). Escalation at 50% gives escalation approvers 5 minutes to respond before expiry.
- **Standard/Extended**: Reminder at 50%, escalation at 80% of the expiry window.
- **Expiry (100%)**: The request expires and agents receive a callback (if configured)

**Policy settings**:
- **Send Reminders**: Toggle on/off per policy (default: on). Note: Reminders are always disabled for critical urgency.
- **Escalation Approvers**: Optional secondary approvers notified at 50% (critical) or 80% (standard/extended)

---

## Step-by-Step Setup

### Step 1: Create Approvers

1. Log into Lassare Portal
2. Navigate to **Approvers**
3. Click **Add Approver**
4. Fill in details:
   ```
   Name: Jane Doe
   Email: jane@example.com
   Notification Channel: Slack DM
   Slack User: @jane (verified)
   ```
5. Click **Save**
6. Repeat for all approvers

**Best Practices**:
- **Use Slack DMs** for time-sensitive approvals (push notifications)
- **Use Slack channels** for team visibility and collaboration
- **Use Email** for executives who prefer email
- **Use Webhooks** for automated approvals via external systems (ServiceNow, Jira, OPA, etc.)

**Learn More**: See [Webhook Approvers Guide](system-approvers.md) for automated approval systems.

---

### Step 2: Create Policies

1. Navigate to **Projects** → Select your project
2. Click **Policies** tab → **Create Policy**
3. Fill in policy details:
   ```
   Name: Production Deployments
   Description: Approvals for production deployments

   Approvers:
   ✓ CTO (Slack DM)
   ✓ Lead Engineer (Slack DM)

   Default Urgency: Critical (15 min timeout)
   Send Reminders: N/A (critical urgency has no reminders)

   Escalation (Optional):
   ✓ Enable escalation
   Escalation Approvers: VP Engineering (notified at 7.5 min if no response)
   ```
4. Click **Save**
5. **Copy the `policy_id`** (e.g., `pol_abc123xyz`)

**Timeline Preview**: When creating a policy, you'll see a timeline preview showing when reminders, escalations, and expiry will occur based on your selected urgency.

---

### Step 3: Use Policy in Your Code

Reference the `policy_id` in your SDK calls:

**Python**:
```python
from lassare import LassareClient, PauseRequest, Urgency

client = LassareClient(api_key="lsk_your_api_key")

response = client.pause_for_human(
    PauseRequest(
        project_id='proj_your_project',
        policy_id='pol_abc123xyz',  # From Portal
        payload={'version': '2.0.0', 'env': 'production'},
        title='Deploy v2.0.0 to production'
    )
)
```

**JavaScript**:
```typescript
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

const response = await client.pauseForHuman({
  projectId: 'proj_your_project',
  policyId: 'pol_abc123xyz',  // From Portal
  payload: { version: '2.0.0', env: 'production' },
  title: 'Deploy v2.0.0 to production'
});
```

---

## Common Policy Patterns

### Pattern 1: Single Approver

**Use case**: Simple approval from one person

```
Policy: Standard Approvals
Approvers: Team Lead (Slack DM)
Urgency: Standard (2.5 hours)
```

### Pattern 2: Multiple Approvers (First-Response-Wins)

**Use case**: Notify multiple people, first to respond wins

```
Policy: On-Call Engineering
Approvers:
  - Engineer 1 (Slack DM)
  - Engineer 2 (Slack DM)
  - Engineer 3 (Slack DM)
Urgency: Critical (15 min)
```

Lassare notifies all three. Whoever clicks Approve/Reject first wins.

### Pattern 3: Tiered Approvals

**Use case**: Different approval levels based on value

```
Policy: Low Value Transactions
Approvers: Team Lead
Urgency: Standard

Policy: High Value Transactions
Approvers: CFO + CEO
Urgency: Critical
```

Your code chooses the policy based on transaction amount:

```python
policy_id = 'pol_high_value' if amount > 10000 else 'pol_standard'

response = client.pause_for_human(
    PauseRequest(
        project_id='proj_payments',
        policy_id=policy_id,
        payload={'amount': amount}
    )
)
```

### Pattern 4: Multi-Channel Notifications

**Use case**: Notify via both Slack and Email

```
Policy: Critical Security Reviews
Approvers:
  - Security Lead (Slack DM + Email)
  - CISO (Email)
Urgency: Critical
```

---

## Managing Policies

### Updating a Policy

1. Navigate to **Projects** → **Policies**
2. Click on the policy to edit
3. Modify approvers, urgency, or description
4. Click **Save**

**Note**: Changes take effect immediately for new requests. Existing requests use the policy configuration at creation time.

### Deleting a Policy

1. Navigate to **Projects** → **Policies**
2. Click on the policy
3. Click **Delete Policy**
4. Confirm deletion

**Warning**: Ensure no code references this `policy_id` before deleting.

### Cloning a Policy

1. Navigate to **Projects** → **Policies**
2. Click on the policy to clone
3. Click **Clone Policy**
4. Modify as needed
5. Save with a new name

---

## Best Practices

### 1. Use Descriptive Names

❌ Bad: `pol_policy1`, `pol_prod`
✅ Good: `pol_production_deploys`, `pol_high_value_transactions`

### 2. Document Policy Purpose

Include clear descriptions explaining when to use each policy:
```
Name: High Value Transactions
Description: Use for transactions over $10,000. Requires CFO approval.
```

### 3. Test Policies in Development

Create development versions of policies for testing:
```
pol_production_deploys_dev  (sends to test Slack channel)
pol_production_deploys_prod (sends to CTO)
```

### 4. Review Policies Regularly

- Quarterly: Review approver assignments
- When team changes: Update Slack channels and emails
- When org restructures: Realign approvers to new roles

### 5. Use Environment-Specific Projects

Instead of multiple API endpoints, use different projects for each environment:
```
proj_api_dev   → Development policies
proj_api_staging → Staging policies
proj_api_prod  → Production policies
```

Your code stays the same, just different `project_id` + `policy_id` per environment.

---

## Troubleshooting

### "Policy not found" Error

**Cause**: Invalid `policy_id` or policy was deleted

**Solution**:
1. Verify policy exists in Portal under **Projects** → **Policies**
2. Check you're using the correct `policy_id` (starts with `pol_`)
3. Ensure the policy belongs to the correct project

### "No approvers configured" Error

**Cause**: Policy has no approvers assigned

**Solution**:
1. Navigate to **Projects** → **Policies** → Select policy
2. Add at least one approver from the Approver Directory
3. Save the policy

### Approver Not Receiving Notifications

**Causes**:
- Approver's Slack channel not verified
- Approver's email invalid
- Slack integration disconnected

**Solutions**:
1. Check approver configuration in **Approvers**
2. Re-verify Slack channel or email
3. Test notification delivery from Portal

---

## Next Steps

- [Slack Integration Guide](slack-notifications.md) - Configure Slack approvers
- [Email Notifications](email-notifications.md) - Set up email approvers
- [Webhook Approvers Guide](system-approvers.md) - Automated approvals via external systems
- [Webhooks Guide](webhooks.md) - Receive real-time decision callbacks to your agent
- [API Reference](../api/reference.md) - Complete API documentation

---

## Need Help?

- **Email**: support@lassare.com
- **Portal**: Use the support form in your Portal
- **FAQ**: [Frequently Asked Questions](../faq.md)
