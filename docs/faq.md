# Frequently Asked Questions (FAQ)

**Last Updated**: 2026-12-04
**Status**: Current

---

Common questions about Lassare approval workflows, integrations, and troubleshooting.

---

## General Questions

### What is Lassare?

Lassare is a policy-based approval workflow platform that integrates with AI agents and applications to add human decision checkpoints. It handles notification delivery (Email, Slack, Webhooks), approval tracking, timeout management, and decision callbacks for external notifications.

### How does Lassare work?

1. Your agent calls `pause_for_human()` with a `policy_id` and **stops execution, waiting for approval**
2. Lassare resolves approvers via the specified policy from Portal's Approver Directory
3. Lassare notifies designated approvers via their configured channels (Email, Slack, or Webhook)
4. Approvers review and make a decision (approve/reject)
5. The SDK receives the decision instantly via WebSocket and returns it to your agent
6. Your agent resumes execution based on the decision

### What approver types does Lassare support?

Lassare has **two approver types** configured in the Approver Directory:

1. **Person Approvers**: Human approvers with one or more notification channels:
   - **Email**: Receive approval links via email
   - **Slack**: Receive interactive buttons via Slack DM or channel
   - Can configure both Email AND Slack for redundancy

2. **System Approvers (Webhook)**: External systems (ServiceNow, Jira, custom workflows) that:
   - Receive approval requests via a configured webhook endpoint
   - Run their own approval workflow
   - Call back with the decision

### What is policy-based routing?

Lassare uses **policy-based routing** where you configure approver workflows in the Portal's Approver Directory. Instead of specifying approvers per-request, you reference a `policy_id` that defines:
- Which approvers should be notified
- Which channels to use (Slack/Email)
- Default urgency levels
- Escalation behavior

---

## Policies & Configuration

### How do I create a policy?

1. Log into the Lassare Portal
2. Navigate to **Projects** → Select your project
3. Click **Policies** tab → **Create Policy**
4. Configure:
   - Policy name and description
   - Approvers from your Approver Directory
   - Notification channels (Slack/Email)
   - Default urgency level
   - Escalation settings
5. Save and copy the `policy_id` (e.g., `pol_xyz789`)
6. Use this `policy_id` in your SDK calls

### What's the difference between policies?

You can create multiple policies for different scenarios:
- `pol_standard`: Team lead approval for routine changes
- `pol_high_value`: Executive approval for large transactions
- `pol_security`: Security team review for sensitive operations
- `pol_compliance`: Compliance officer approval for regulatory matters

Each policy can have different approvers, urgency levels, and escalation rules.

### Can I override a policy for a specific request?

All approver routing is done via policies. Per-request overrides (`override_approvers`) have been simplified away. If you need different approval behavior, create a separate policy for that use case.

---

## Using `pause_for_human()`

### What is `pause_for_human()`?

`pause_for_human()` is the SDK method that creates an approval request using policy-based routing.

**Python example**:
```python
from lassare import LassareClient, PauseRequest, Urgency

client = LassareClient(api_key="lsk_your_api_key")

response = client.pause_for_human(
    PauseRequest(
        project_id='proj_abc123',
        policy_id='pol_high_value',  # From Portal
        payload={
            'order_id': '12345',
            'amount': 50000,
            'customer': 'ACME Corp'
        },
        title='Approve $50K transaction',
        description='Customer ACME Corp requested $50K payment',
        urgency=Urgency.CRITICAL  # Override policy default for this urgent request
    )
)

if response.status == RequestStatus.APPROVED:
    process_transaction(response.payload)
else:
    reject_transaction(response.payload)
```

**JavaScript example**:
```typescript
import { LassareClient, Urgency } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

const response = await client.pauseForHuman({
  projectId: 'proj_abc123',
  policyId: 'pol_high_value',  // From Portal
  payload: {
    orderId: '12345',
    amount: 50000,
    customer: 'ACME Corp'
  },
  title: 'Approve $50K transaction',
  description: 'Customer ACME Corp requested $50K payment',
  urgency: Urgency.CRITICAL  // Override policy default for this urgent request
});
```

### How do I pass context to approvers?

Use the `payload` parameter to include any JSON-serializable data:

```python
response = client.pause_for_human(
    PauseRequest(
        # ... other params ...
        payload={
            'order_id': '12345',
            'customer_email': 'customer@example.com',
            'amount': 50000,
            'reason': 'Bulk order discount'
        }
    )
)
```

This data is:
- Displayed to approvers (Email/Slack/Webhook)
- Included in decision callbacks (if configured)
- Returned by the SDK when the decision is made

### What happens if an approval times out?

If no decision is made within the timeout period (based on urgency):

1. The approval request is automatically marked as expired
2. Your application receives an `expired` status
3. Webhook callback is sent with `event: "request.expired"`

**Handling timeouts**:
```python
status = client.get_request_status(request_id)

if status.status == RequestStatus.EXPIRED:
    # Approval timed out
    log_timeout(request_id)
    send_notification("Approval request timed out")
```

---

## Decision Callbacks (Optional)

### What are decision callbacks?

Decision callbacks send a notification to any URL when a decision is made or the request expires. This is useful for:
- Notifying external systems (logging, audit, workflows)
- Event-driven architectures
- Serverless agents that can't maintain long connections

**Note**: For agents using the SDK, `pause_for_human()` blocks until decision - no callback needed.

### How do I configure decision callbacks?

Include `callbackUrl` in your request:

```python
response = client.pause_for_human(
    PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_xyz789",
        payload={"version": "2.0.0"},
        title="Deploy to production",
        # Optional: Get notified when decision is made
        callback_url="https://your-system.com/decision-callback",
        callback_secret="your-secret-for-hmac",
        callback_events=["decided", "expired"]
    )
)
```

**Note**: See [Decision Callbacks Guide](guides/webhooks.md) for complete implementation.

### When should I use decision callbacks?

**SDK blocking** (simplest for agents):
- `pause_for_human()` blocks until decision
- No callback or polling needed

**Decision callbacks** (for external notifications):
- Notify logging/audit systems
- Trigger downstream workflows
- Serverless/event-driven architectures
- Requires publicly accessible HTTPS endpoint

---

## Webhook Approvers (External Systems)

### What are webhook approvers?

Webhook approvers are **System Approvers** - one of **two approver types** (Person or System).

**Setup**:
1. Configure webhook endpoint in Portal → Settings → Webhooks
2. Create System Approver in Portal → Approvers → Select "System (webhook)"
3. Choose the webhook you configured in step 1

**How it works when assigned to a policy**:
1. Lassare sends the approval request TO the external system via webhook
2. The external system runs its workflow (creates ticket, routes to humans, etc.)
3. The external system calls back `POST /v1/decision` with the approval/rejection

### How do I set up webhook approvers?

1. **Portal → Approvers → Add Approver → Webhook**
2. Configure webhook URL, authentication, payload template
3. Assign webhook approver to a policy
4. Use that policy in your `pause_for_human()` calls

**Note**: See [Webhook Approvers Guide](guides/system-approvers.md) for complete setup.

---

## Troubleshooting

### API Errors

#### "Authentication required" (401)

**Cause**: Invalid or missing API key

**Solution**:
1. Verify your API key in the Portal under **Settings** > **API Keys**
2. Ensure you're using the correct key for your environment (dev vs prod)
3. Check that the key hasn't been revoked

#### "Policy not found" (400)

**Cause**: Invalid or non-existent `policy_id`

**Solution**:
1. Verify the policy exists in Portal under **Projects** → **Policies**
2. Check that you're using the correct policy ID (e.g., `pol_xyz789`)
3. Ensure the policy belongs to your project

#### "Rate limit exceeded" (429)

**Cause**: Too many API requests in a short period

**Solution**:
1. Wait the number of seconds given in the error message, then retry
2. Implement exponential backoff in your retry logic

### Slack Integration

#### "Slack notifications not delivered"

**Cause**: Approver not configured in Approver Directory or channel settings incorrect

**Solution**:
1. Verify approver exists in Portal under **Approvers**
2. Check that Slack integration is connected
3. Ensure approver has verified their Slack channel

#### "Slack buttons don't work"

**Cause**: Slack app permissions issue

**Solution**:
1. Check that the Lassare Slack app is installed in your workspace
2. Verify the app has `chat:write` and `im:write` permissions
3. Re-authorize the Slack integration from the Portal if necessary

### Email Notifications

#### "Emails not arriving"

**Cause**: Email filtering or configuration issue

**Solution**:
1. Check spam/junk folders
2. Whitelist `notifications@lassare.com` in your email provider
3. Verify email addresses are correct in Approver Directory
4. Check Portal logs for email delivery status

#### "Email approval links expire"

**Cause**: Links expire after 24 hours for security

**Solution**:
- Request a new approval if the link expired
- Use Slack approvers for time-sensitive approvals (instant notifications)
- Use decision callbacks for real-time notifications (optional)

#### "Can I send emails from my own domain?"

**Solution**:
Yes! You can configure custom email domains to send approval notifications from your own address (e.g., `approvals@yourcompany.com`).

1. Go to **Settings** → **Email** in the Portal
2. Click "Add Domain" and enter your domain
3. Add the required DNS records (SPF and DKIM)
4. Click "Verify DNS" to confirm setup
5. Set as default to use for all notifications

See [Email Notifications Guide](guides/email-notifications.md) for detailed setup instructions.

---

## Security

### How is my data secured?

- **Encryption**: All data encrypted in transit (TLS 1.3) and at rest (AES-256)
- **Authentication**: API keys with company-scoped access control
- **Authorization**: All resources scoped to your company via API key
- **PII Redaction**: Automatic detection and redaction of sensitive data in logs
- **Audit Logs**: All actions logged with retention

### How do I report a security issue?

Email hello@lassare.com with:
- Description of the issue
- Steps to reproduce (if applicable)
- Your contact information

We respond to security reports within 24 hours.

---

## Getting Help

### Where can I find more documentation?

- **Quickstart**: [Getting Started Guide](getting-started/quickstart.md)
- **API Reference**: [API Documentation](api/reference.md)
- **SDK Guides**: [Python SDK](sdks/python.md) | [JavaScript SDK](sdks/javascript.md)
- **Guides**: [Webhooks](guides/webhooks.md) | [Troubleshooting](guides/troubleshooting.md)

### How do I contact support?

- **Email**: support@lassare.com (response within 24 hours)
- **Portal**: Use the support form in the Portal

### What information should I include in support requests?

1. **Description**: What you're trying to do and what's happening
2. **Error messages**: Full error text and stack traces
3. **Request IDs**: From API responses or Portal logs
4. **Timestamps**: When the issue occurred (with timezone)
5. **Environment**: dev/staging/prod
6. **Code snippets**: Relevant code (with secrets removed)

**Example**:
```
Subject: Webhook delivery failing with timeout

Description:
Our webhook endpoint at https://api.example.com/lassare/webhook is receiving
requests but they're timing out after 30 seconds.

Error: "Webhook delivery failed: Connection timeout"
Request ID: req_abc123xyz
Timestamp: 2025-12-12T14:30:00Z (UTC)
Environment: production
Project: proj_xyz789

Code:
[Paste relevant webhook handler code]
```

---

## Still Need Help?

If you can't find an answer here:

1. **Search documentation**: [docs.lassare.com](https://docs.lassare.com)
2. **Contact support**: support@lassare.com

We're here to help! 🚀
