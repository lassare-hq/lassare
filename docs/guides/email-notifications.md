# Email Notifications

**Last Updated**: 2026-12-04
**Status**: Current

---

**Reliable email delivery with DKIM signing and domain verification**

---

## Overview

Lassare Gateway sends email notifications to human approvers when decision requests are created. All emails are sent from a verified, DKIM-signed domain for optimal deliverability.

---

## Email Configuration

### Default Configuration (@lassare.com)

**From Address**: `Lassare Notifications <notifications@lassare.com>`

**Domain**: `lassare.com`

**Signing**: All emails are DKIM-signed for authentication and deliverability

**Verification**: Domain verified in AWS SES with SPF and DKIM records

This is the default configuration. No setup required.

---

### Custom Domain Configuration

You can configure custom sending domains to send approval notifications from their own email addresses (e.g., `approvals@yourcompany.com`).

**Benefits**:
- Brand consistency with your company domain
- Better email deliverability (recipient trust)
- Custom "from" address for your organization

**Note**: Custom domains apply to **approval notification emails** (sent when your agents create decision requests). System emails from Lassare (such as approver verification emails and account notifications) are always sent from `@lassare.com`.

#### Setting Up a Custom Domain

1. **Navigate to Email Settings**: In the Portal, go to **Settings** → **Email**

2. **Add Your Domain**:
   - Click "Add Domain"
   - Enter your domain (e.g., `yourcompany.com`)
   - Enter the email prefix (e.g., `approvals` for approvals@yourcompany.com)

3. **Configure DNS Records**: Add the following records to your domain's DNS:

   **SPF Record** (TXT):
   ```
   Host: yourcompany.com
   Value: v=spf1 include:amazonses.com ~all
   ```

   **DKIM Records** (CNAME):
   The Portal will provide 3 CNAME records to add. Each looks like:
   ```
   Host: <token>._domainkey.yourcompany.com
   Value: <token>.dkim.amazonses.com
   ```

4. **Verify Domain**: Click "Verify DNS" to check your records
   - DNS propagation can take up to 72 hours (typically 15-30 minutes)
   - The domain status will change from "Pending" to "Verified" when complete

5. **Set as Default** (optional): Once verified, you can set the custom domain as default for all email notifications

Once set as default, the Gateway automatically sends all approval emails from your custom domain. No additional configuration needed.

#### Managing Custom Domains

In the Email Settings page, you can:
- **View all domains**: See status, from address, and verification state
- **Verify pending domains**: Re-check DNS after configuration
- **Set default domain**: Choose which domain to use for sending
- **Remove domains**: Delete domains you no longer need

---

### API Endpoint

**API Endpoint**: `https://api.lassare.com` (all customers)

**Default Sender Email**: `notifications@lassare.com` (or your custom domain)

**Note**: Environment selection (dev/staging/production) is configured per-project in the Portal, not via different API endpoints.

---

## Email Structure

### Subject Line

```
[Lassare] {urgency_indicator} {title}
```

**Examples**:
- `[Lassare] 🔴 Critical: Deploy to production`
- `[Lassare] 🟡 Standard: Update database schema`
- `[Lassare] 🟢 Extended: Review quarterly report`

**Urgency Indicators**:
- 🔴 **Critical**: Urgent action required (30 min timeout)
- 🟡 **Standard**: Normal priority (2.5 hour timeout)
- 🟢 **Extended**: Low priority (24 hour timeout)

---

### Email Body

Email notifications include:

1. **Header**: Request title with urgency badge
2. **Description**: Detailed description of the decision request
3. **Metadata Section**: Context payload fields
4. **Timestamps**:
   - Created at
   - Expires at
   - Time remaining
5. **Action Buttons**:
   - **Approve** button (green)
   - **Reject** button (red)
   - **View Details** link
6. **Footer**: Company information and support contact

---

## Action Links

### Secure JWT Tokens

All email action buttons include JWT-secured links:

```
https://app.lassare.com/decision/{request_id}?action=approve&token={jwt_token}
```

**Token Claims**:
- `request_id`: Decision request identifier
- `action`: approve, reject, or view
- `email`: Approver email address
- `exp`: Expiration timestamp (matches request expiry)

**Security Features**:
- Time-limited (expires with request)
- Single-use per action
- HMAC-signed for integrity
- Email-bound (can't be used by different approver)

---

### Web UI URL

Approval action links point to:

| Environment | Web UI Base URL |
|-------------|-----------------|
| **Production** | `https://app.lassare.com` |

---

## DKIM Signing

### What is DKIM?

**DomainKeys Identified Mail (DKIM)** is an email authentication method that:
- Proves emails originate from `lassare.com`
- Prevents email spoofing
- Improves deliverability (reduces spam filtering)
- Protects sender reputation

---

### How DKIM Works

1. **Signing**: AWS SES signs each email with a private key
2. **DNS Record**: Public key published in DNS (`_domainkey.lassare.com`)
3. **Verification**: Receiving mail servers verify signature using DNS
4. **Result**: Email passes DKIM checks and bypasses spam filters

**DKIM Header Example**:
```
DKIM-Signature: v=1; a=rsa-sha256; c=relaxed/relaxed; d=lassare.com;
  s=lassare-ses; h=from:to:subject:date:message-id;
  bh=abc123...; b=xyz789...
```

---

## Deliverability Best Practices

### For Administrators

To ensure reliable email delivery:

1. **Whitelist Sender**: Add `notifications@lassare.com` to email allowlists
2. **Check Spam Folders**: Initially monitor spam for first few emails
3. **Domain Verification**: Ensure DNS records are correctly configured
4. **Engagement**: Click email links regularly to build sender reputation
5. **Feedback Loop**: Report any delivery issues to support@lassare.com

---

### For End Users (Approvers)

If you're not receiving email notifications:

1. **Check Spam/Junk Folder**: Emails may be filtered initially
2. **Mark as Not Spam**: Train your email client to trust the sender
3. **Add to Contacts**: Add `notifications@lassare.com` to contacts
4. **Check Email Filters**: Verify no rules are blocking Lassare emails
5. **Verify Email Address**: Ensure your email is correct in company settings

---

## Email Templates

### Critical Urgency Template

```html
Subject: [Lassare] 🔴 Critical: Deploy to production

Dear Team,

You have a CRITICAL decision request requiring immediate attention:

┌─────────────────────────────────────────┐
│ 🔴 CRITICAL                             │
│ Deploy to production                    │
└─────────────────────────────────────────┘

Description:
Deploy version 2.0.0 to production environment

Context:
• Version: 2.0.0
• Environment: production
• Changes: Feature A, Bug fix B

⏱️ Timeframe:
• Created: Oct 28, 2025 10:00 AM
• Expires: Oct 28, 2025 10:30 AM
• Time Remaining: 30 minutes

[Approve ✓]  [Reject ✗]  [View Details]

This is an automated notification from Lassare Gateway.
Need help? Contact support@lassare.com
```

---

### Standard Urgency Template

```html
Subject: [Lassare] 🟡 Standard: Update database schema

Dear Team,

You have a decision request pending:

┌─────────────────────────────────────────┐
│ 🟡 STANDARD                             │
│ Update database schema                  │
└─────────────────────────────────────────┘

Description:
Add new user_preferences table for personalization

Context:
• Database: production
• Tables Affected: 1 new table
• Downtime: None expected

⏱️ Timeframe:
• Created: Oct 28, 2025 10:00 AM
• Expires: Oct 28, 2025 12:30 PM
• Time Remaining: 2.5 hours

[Approve ✓]  [Reject ✗]  [View Details]

This is an automated notification from Lassare Gateway.
Need help? Contact support@lassare.com
```

---

## Email Headers

### Standard Headers

All Lassare emails include:

```
From: Lassare Notifications <notifications@lassare.com>
Reply-To: support@lassare.com
X-Lassare-Request-ID: req_abc123
X-Lassare-Urgency: standard
X-Lassare-Environment: production
X-Mailer: Lassare Gateway v1.0
```

### Authentication Headers

AWS SES adds authentication headers automatically:

```
DKIM-Signature: v=1; a=rsa-sha256; ...
Authentication-Results: dkim=pass; spf=pass; dmarc=pass
```

---

## Testing Email Delivery

### Manual Testing

1. Create a test decision request via API:

```python
from lassare import LassareClient

client = LassareClient(
    api_key="lsk_...",
    # base_url defaults to https://api.lassare.com
)

response = client.pause_for_human(
    company_id="comp_test",
    project_id="proj_test",
    title="Test Email Notification",
    description="Verify email delivery works",
    urgency="standard"
)

print(f"Request created: {response['requestId']}")
print("Check your email for notification")
```

2. Check your inbox for email from `notifications@lassare.com`
3. Verify email content, formatting, and action buttons
4. Click "Approve" or "Reject" to test decision submission

---

### Troubleshooting Delivery

If test email doesn't arrive:

1. **Check Spam Folder**: May be filtered on first send
2. **Verify SES Status**: Check AWS SES console for sending quota
3. **Check CloudWatch Logs**:
   ```bash
   aws logs tail /aws/lambda/lassare-notification-worker \
     --region us-east-1 --since 5m --format short
   ```
4. **Verify SQS Queue**: Check if notifications are queued
5. **Check DynamoDB**: Verify HumanApprover records exist

---

## Email Metrics

### Tracking Deliverability

AWS SES provides metrics for:

- **Send Rate**: Emails sent per second
- **Bounce Rate**: Percentage of bounced emails
- **Complaint Rate**: Spam complaints received
- **Delivery Rate**: Successfully delivered emails

**Recommended Thresholds**:
- Bounce Rate: < 5%
- Complaint Rate: < 0.1%
- Delivery Rate: > 95%

---

### Monitoring

Monitor email delivery health:

```bash
# Check SES sending statistics
aws ses get-send-statistics --region us-east-1

# Check bounce notifications
aws sqs receive-message \
  --queue-url https://sqs.us-east-1.amazonaws.com/.../ses-bounces \
  --region us-east-1
```

---

## Bounce Handling

### Hard Bounces

**Definition**: Permanent delivery failures (invalid email address)

**Automatic Actions**:
1. AWS SES logs bounce in CloudWatch
2. Email address added to suppression list
3. Future sends to address blocked
4. Admin notified of invalid approver email

**Manual Resolution**:
1. Update approver email address in company settings
2. Remove address from SES suppression list
3. Retry notification with corrected address

---

### Soft Bounces

**Definition**: Temporary delivery failures (mailbox full, server down)

**Automatic Actions**:
1. AWS SES retries delivery (up to 3 attempts)
2. Exponential backoff between retries
3. Final failure logged in CloudWatch

**Manual Resolution**:
1. Contact approver to resolve mailbox issue
2. Manually resend notification if needed

---

## Compliance

### Email Regulations

Lassare complies with:

- **CAN-SPAM Act** (US): Includes physical address and unsubscribe mechanism
- **GDPR** (EU): Processes email addresses with legal basis (legitimate interest)
- **CASL** (Canada): Includes identification and contact information

---

### Unsubscribe Handling

Users cannot unsubscribe from decision notifications as they are:
- **Transactional** (not marketing)
- **Required for system operation**
- **User-initiated** (via decision request)

To stop receiving notifications:
1. Remove yourself from company approvers list
2. Contact administrator to update notification preferences

---

## Support

### Email Delivery Issues

If you experience email delivery problems:

1. **Check Spam Folder**: First place to look
2. **Verify Email Address**: Ensure correct in system
3. **Contact Support**: [support@lassare.com](mailto:support@lassare.com)
4. **Provide Details**:
   - Request ID
   - Expected recipient email
   - Timestamp of request
   - Environment (dev/staging/prod)

---

### Technical Support

For technical questions about email integration:

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **Documentation**: [docs.lassare.com](https://docs.lassare.com)
- **API Reference**: [api.lassare.com/docs](https://api.lassare.com/docs)

---

## Related Documentation

- [API Overview](../api/overview.md) - API endpoints and authentication
- [Webhooks Guide](webhooks.md) - Alternative to email polling
- [Troubleshooting](troubleshooting.md) - Common issues and solutions
