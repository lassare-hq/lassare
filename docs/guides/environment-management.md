# Environment Management

**Last Updated**: 2025-12-15
**Status**: Current

---

This guide explains how to use environment-scoped resources in Lassare to safely manage staging and production approvers and webhooks.

## Overview

Lassare supports environment-scoped resources that let you:

- **Prevent accidental production changes**: Staging-only users cannot modify production resources
- **Separate staging and production configurations**: Use different approvers/webhooks for each environment
- **Promote safely**: Move configurations from staging to production with a guided workflow

## Environment Scopes

Every approver and webhook can have one of three environment scopes:

| Scope | Description | Who Can Modify |
|-------|-------------|----------------|
| **All Environments** (default) | Works in both staging and production | Users with production access |
| **Staging** | Only works in staging projects | Users with staging or production access |
| **Production** | Only works in production projects | Users with production access only |

### Backward Compatibility

Existing approvers and webhooks automatically have "All Environments" scope, so they continue working everywhere without changes.

## Person Approvers

Person approvers (email/Slack) have their own environment scope:

```
Approvers → Add Approver
```

When creating a person approver, select the environment scope:

- **All Environments**: This approver can be used in policies for any project
- **Staging Only**: This approver can only be used in staging project policies
- **Production Only**: This approver can only be used in production project policies

### Example: Environment-Specific Approvers

```
# Staging-only approver for testing
- ID: "qa-approver"
- Environment: Staging
- Channel: qa-team@company.com

# Production-only approver for live decisions
- ID: "cfo-approver"
- Environment: Production
- Channel: cfo@company.com

# Global approver for all environments
- ID: "security-team"
- Environment: All Environments
- Channel: security@company.com
```

## System Approvers (Webhooks)

System approvers inherit their environment from their webhook configuration:

1. First, create an environment-scoped webhook:
   ```
   Settings → Webhooks → Add Webhook
   - Environment: Staging (or Production)
   ```

2. Then, create a system approver using that webhook:
   ```
   Approvers → Add System Approver
   - Webhook: Select your staging webhook
   - Environment: (Inherited from webhook - shown as read-only)
   ```

The system approver automatically inherits the webhook's environment and can only be used in matching policies.

## Policy Compatibility

When assigning approvers to a policy, only compatible approvers are available:

| Policy's Project Environment | Compatible Approvers |
|-----------------------------|---------------------|
| Staging | Global + Staging-scoped approvers |
| Production | Global + Production-scoped approvers |

### Validation

If you try to assign an incompatible approver, you'll see an error:

```
Invalid approvers: staging-approver (environment mismatch: staging → production).
All approvers must be compatible with the project's environment.
```

## Promotion Workflow

When you're ready to move a staging configuration to production, use the promotion workflow:

### Project Promotion Wizard

When promoting a staging project to production:

1. Go to your staging project
2. Click **Promote to Production**
3. The wizard guides you through mapping staging resources to production:
   - **Person Approvers**: Map to existing production approvers or make them global
   - **System Approvers**: Map to existing production system approvers (created from production webhooks)
   - **Webhooks**: Map to existing production webhooks

### Promotion Restrictions

To maintain consistency and security, the promotion wizard has these restrictions:

| Resource Type | "Create New" | "Use Existing" | "Make Global" |
|---------------|--------------|----------------|---------------|
| Person Approver (verified emails) | ✅ | ✅ | ✅ (notified) |
| Person Approver (unverified emails) | ❌ | ✅ | ✅ (notified) |
| System Approver | ❌ | ✅ | N/A |
| Webhook | ❌ | ✅ | ❌ |

**Why these restrictions?**

- **Person Approvers with unverified emails**: Cannot create new production approvers if email channels haven't been verified. Verify emails first or use an existing production approver.
- **System Approvers**: Cannot create during promotion. Webhooks must be created and tested in **Settings → Webhooks** first to ensure the production endpoint works.
- **Webhooks**: Cannot be made global during promotion. Webhook URLs are typically environment-specific (e.g., `staging.example.com` vs `example.com`). Create separate production webhooks.

### What Happens When "Make Global" is Selected

When you change a Person Approver's scope from staging to global:
- The approver becomes available in all environments
- **Email notifications** are sent to all email channels informing them of the scope change
- The change is immediate - they'll receive both staging and production approval requests

### Promoting Individual Approvers

1. Go to **Approvers**
2. Find a staging-scoped approver that's verified
3. Click **Promote to Production**
4. Follow the wizard:
   - **Step 1**: Review the staging approver configuration
   - **Step 2**: Set the production approver ID (defaults to `{id}-prod`)
   - **Step 3**: Confirm and promote

The wizard creates a production copy and links them together for tracking.

### What Gets Copied

When promoting a person approver:
- Display name (with " (Production)" suffix)
- Channel configuration (email channels are auto-verified if already verified at company level)
- Approver type

When promoting a system approver:
- You must first create the production webhook in **Settings → Webhooks**
- Then create a system approver pointing to the production webhook
- The promotion wizard only allows mapping to existing production system approvers

## Email Verification and Promotion

The promotion wizard enforces email verification for person approvers. You cannot create a new production approver with an unverified email during promotion.

**Key points:**
- Emails verified in staging are automatically available for production approvers
- The promotion wizard shows which emails are verified vs pending
- Use "Use Existing" to map to an existing production approver with verified emails

**Learn more:** [Company-Level Email Verification](./approvers.md#company-level-email-verification)

## Access Control

Environment access is controlled by user roles:

| User Access | Can Modify Global | Can Modify Staging | Can Modify Production |
|-------------|-------------------|--------------------|-----------------------|
| Staging Only | No | Yes | No |
| Production | Yes | Yes | Yes |
| Admin | Yes | Yes | Yes |

### Why Global Requires Production Access

Resources scoped to "All Environments" affect production, so modifying them requires production access. This prevents staging-only users from accidentally impacting production.

## Best Practices

### 1. Start with Staging-Scoped Resources

Create new approvers and webhooks with staging scope first:
- Test thoroughly in staging projects
- Verify email channels and webhook connectivity
- Promote to production when ready

### 2. Use Linked Resources for Tracking

After promotion, the staging and production approvers are linked:
- View the linked approver from either side
- Changes to staging don't affect production
- Easy to track which staging config maps to which production config

### 3. Separate Webhook URLs by Environment

For system approvers, configure different webhook URLs:
- Staging: `https://staging.ticketing.company.com/lassare`
- Production: `https://ticketing.company.com/lassare`

This ensures staging approval requests don't create production tickets.

### 4. Audit Environment Changes

Check the activity log to see environment-related changes:
- `approver_promoted`: Staging approver promoted to production
- `approver_created`: New approver with environment scope
- `webhook_created`: New webhook with environment scope

## API Reference

### Create Approver with Environment

```bash
POST /api/v1/approvers
Content-Type: application/json

{
  "approverId": "staging-cfo",
  "displayName": "CFO (Staging)",
  "approverType": "person",
  "environmentId": "staging",
  "channels": [
    {
      "channelType": "email",
      "channelId": "cfo-staging@company.com"
    }
  ]
}
```

### Get Compatible Approvers

```bash
GET /api/v1/approvers/compatible?environment=production
```

Returns only approvers that can be used in production policies.

### Promote Approver

```bash
POST /api/v1/approvers/staging-cfo/promote
Content-Type: application/json

{
  "productionApproverId": "production-cfo",
  "copyChannels": true
}
```

## Troubleshooting

### "Cannot assign approver to policy"

**Cause**: The approver's environment doesn't match the project's environment.

**Solution**: Either:
1. Change the approver's environment scope (if you have access)
2. Use a different approver with compatible scope
3. Use a global ("All Environments") approver

### "Production access required"

**Cause**: You're trying to modify a global or production-scoped resource without production access.

**Solution**: Contact your admin to request production environment access.

### "Cannot promote: approver is not staging-scoped"

**Cause**: The promote action is only available for staging-scoped approvers.

**Solution**: The approver is either global or already production-scoped. Global approvers don't need promotion.

## Related Topics

- [Approvers](./approvers.md) - Overview of approver types and email verification
- [Policy Configuration](./policy-configuration.md) - Setting up approval policies
- [System Approvers](./system-approvers.md) - Webhook-based approvers
- [Troubleshooting](./troubleshooting.md) - Common issues and solutions
