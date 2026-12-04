# Approvers

**Last Updated**: 2025-12-15
**Status**: Current

---

**Configure who can approve decision requests in your organization**

---

## Overview

Approvers are the people or systems that receive and respond to decision requests. When an AI agent pauses for human approval, Lassare routes the request to the configured approvers based on your policies.

---

## Approver Types

Lassare supports two types of approvers:

| Type | Description | Use Case |
|------|-------------|----------|
| **Person Approver** | Human approvers notified via email or Slack | Manual review, compliance sign-off |
| **System Approver** | External systems that receive webhooks | Automated approval, ticketing integration |

### Person Approvers

Person approvers are individuals who manually review and decide on requests. They're notified through one or more channels:

- **Email**: Receive approval requests via email with approve/reject buttons
- **Slack**: Receive approval requests as Slack DMs or channel messages

A single person approver can have multiple channels configured. For example, someone might receive both email and Slack notifications for critical requests.

**Setup guides:**
- [Email Notifications](./email-notifications.md) - Configure email channels
- [Slack Notifications](./slack-notifications.md) - Configure Slack channels

### System Approvers

System approvers are external systems (ServiceNow, Jira, custom APIs) that receive approval requests via webhook and can respond programmatically. This enables:

- Automated approval based on business rules
- Integration with existing ticketing systems
- Policy engine integration (OPA, custom rules)

System approvers require a webhook configuration that defines where to send requests and how to authenticate.

**Setup guide:** [System Approvers (Webhooks)](./system-approvers.md)

---

## Company-Level Email Verification

When you add an email channel to an approver, that email must be verified to prevent unauthorized people from receiving approval requests.

### How It Works

1. **First-time verification**: When you add a new email address, a verification email is sent
2. **Company-level tracking**: Once verified, the email is remembered for your entire company
3. **Reuse without re-verification**: The same email on another approver doesn't require re-verification

### Example Flow

```
1. Create "Staging Reviewer" approver with alice@company.com
   → Verification email sent to alice@company.com
   → Alice clicks the verify link
   → Email is now verified for the company

2. Later, create "Production Reviewer" approver with alice@company.com
   → No verification needed - email already verified
   → Approver is immediately active
```

### Benefits

- **Faster setup**: Create multiple approvers with the same email without waiting
- **Streamlined promotion**: Production approvers can use emails already verified in staging
- **Reduced friction**: No redundant verification emails for known addresses

### When Re-Verification is Required

Re-verification is only needed when:
- An email is used for the first time in your company
- An admin removes an email from the verified list

### Viewing Verified Emails (Admin)

Administrators can view all verified emails via the API:

```bash
curl -X GET "https://api.lassare.com/api/v1/companies/{companyId}/verified-emails" \
  -H "Authorization: Bearer {token}"
```

---

## Environment Scoping

Approvers can be scoped to specific environments:

| Scope | Description |
|-------|-------------|
| **Staging** | Only receives requests from staging projects |
| **Production** | Only receives requests from production projects |
| **Global** | Receives requests from all environments |

### Why Use Environment Scoping?

- **Test safely**: Staging approvers don't see production requests
- **Separate concerns**: Different teams for staging vs production approval
- **Gradual rollout**: Test new approvers in staging before promoting to production

**Learn more:** [Environment Management](./environment-management.md)

---

## Creating Approvers

### In the Portal

1. Go to **Approvers**
2. Click **Add Approver**
3. Choose **Person** or **System**
4. Configure channels (for Person) or select webhook (for System)
5. Set environment scope
6. Save

### Via API

```bash
# Create a person approver with email channel
curl -X POST "https://api.lassare.com/api/v1/approvers" \
  -H "Authorization: Bearer {token}" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Release Manager",
    "type": "person",
    "channels": [{
      "type": "email",
      "address": "release-manager@company.com"
    }],
    "environmentId": "env_staging"
  }'
```

---

## Assigning Approvers to Policies

Approvers are assigned to policies, which determine routing rules:

1. Go to **Projects** → **[Your Project]** → **Policies**
2. Select or create a policy
3. Add approvers to the policy
4. Configure approval requirements (any approver vs all approvers)

**Learn more:** [Policy Configuration](./policy-configuration.md)

---

## Best Practices

### Start with Staging Scope

Create new approvers with staging scope first:
- Test the notification flow
- Verify email/Slack channels work
- Confirm webhook integration responds correctly
- Promote to production when ready

### Use Descriptive Names

Name approvers by their role or team:
- "Release Manager - Staging"
- "Security Team"
- "ServiceNow Production Queue"

### Verify Emails Before Promotion

When promoting staging configurations to production, ensure all email channels are verified. The promotion wizard will block creation of new approvers with unverified emails.

### Separate Webhook URLs by Environment

For system approvers, use environment-specific webhook URLs:
- Staging: `https://staging.ticketing.company.com/lassare`
- Production: `https://ticketing.company.com/lassare`

This prevents staging requests from creating production tickets.

---

## Related Topics

- [Email Notifications](./email-notifications.md) - Email channel configuration
- [Slack Notifications](./slack-notifications.md) - Slack channel configuration
- [System Approvers (Webhooks)](./system-approvers.md) - Webhook-based approvers
- [Environment Management](./environment-management.md) - Environment scoping and promotion
- [Policy Configuration](./policy-configuration.md) - Routing rules

---

**Need help?** Contact support@lassare.com
