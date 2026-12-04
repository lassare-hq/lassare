# Audit Trail & Compliance

**Last Updated**: 2026-12-04
**Status**: Current

---

## Overview

Lassare maintains a complete audit trail of all approval requests and decisions, providing the accountability and traceability required for compliance frameworks.

Every action in the system is logged with:
- **Who** performed the action
- **What** action was taken
- **When** it occurred (UTC timestamp)
- **Context** of the decision (original payload, comments)

---

## What Gets Logged

### Request Lifecycle Events

| Event | Description | Logged Data |
|-------|-------------|-------------|
| **Request Created** | Agent calls `pause_for_human()` | Project ID, policy, payload, urgency, requester |
| **Notification Sent** | Approver notified via Slack/email | Channel, recipient, delivery status |
| **Reminder Sent** | Reminder at 50% of timeout | Channel, recipient |
| **Escalation Triggered** | Escalation at 80% of timeout | Escalation approvers notified |
| **Decision Made** | Approver approves or rejects | Who decided, decision, comment, timestamp |
| **Request Expired** | Timeout reached without decision | Expiry time, notification history |
| **Request Cancelled** | Admin cancels pending request | Who cancelled, reason |

### Portal Activity

| Event | Description |
|-------|-------------|
| **Policy Created/Updated/Deleted** | Policy configuration changes |
| **Approver Added/Removed** | Approver directory changes |
| **API Key Generated/Revoked** | API key lifecycle |
| **Team Member Invited/Removed** | Team management |

---

## Viewing the Audit Trail

### In the Portal

1. Navigate to **Activity** in the sidebar
2. Filter by:
   - **Date range**: Select start and end dates
   - **Project**: Filter by specific project
   - **Status**: Approved, Rejected, Expired, Cancelled
   - **Approver**: Filter by who made the decision

Each entry shows:
- Request title and description
- Decision and approver
- Timestamp
- Original payload (with PII fields redacted)

### Via API

Retrieve request details including full decision history:

```bash
curl -H "Authorization: Bearer YOUR_API_KEY" \
  https://api.lassare.com/v1/requests/req_abc123
```

Response includes:
```json
{
  "requestId": "req_abc123",
  "status": "approved",
  "title": "Deploy to production",
  "createdAt": "2026-03-04T10:00:00Z",
  "decidedAt": "2026-03-04T10:05:00Z",
  "decidedBy": "user@example.com",
  "decision": "approve",
  "comment": "Approved for deployment",
  "notificationHistory": [
    {
      "channel": "slack",
      "recipientId": "U1234567890",
      "sentAt": "2026-03-04T10:00:05Z",
      "status": "delivered"
    }
  ]
}
```

---

## Data Retention

| Data Type | Retention Period |
|-----------|-----------------|
| Request records | 90 days (active), archived after |
| Decision details | 90 days (active), archived after |
| Notification logs | 30 days |
| Portal activity logs | 90 days |

---

## Compliance Features

### PII Redaction

Sensitive data in request payloads can be automatically redacted in logs:

```python
response = client.pause_for_human(PauseRequest(
    project_id="proj_abc",
    payload={
        "customer_email": "john@example.com",
        "amount": 5000,
        "ssn": "123-45-6789"
    },
    pii_fields=["customer_email", "ssn"],
    title="Approve refund"
))
```

PII fields are:
- Redacted in all log views and audit trails
- Stored encrypted at rest
- Visible only to the assigned approvers in notifications

### Encryption

- **In transit**: TLS 1.2+ for all API and WebSocket connections
- **At rest**: AES-256 encryption (AWS-managed keys) for all stored data
- **Secrets**: API keys and integration tokens stored in AWS Secrets Manager

### Access Control

- **Role-based access**: Admin and Member roles control who can view audit trails
- **Company isolation**: Each company's data is fully isolated (multi-tenant by design)
- **API key scoping**: Keys are project-scoped to limit blast radius

---

## Best Practices

1. **Always use PII fields**: Mark sensitive data with `pii_fields` to keep audit logs clean
2. **Add meaningful titles**: Request titles appear in audit trails — make them descriptive
3. **Include comments**: Rejection reasons provide context for compliance reviews
4. **Use policies**: Named policies in audit trails show which approval process was followed
5. **Regular reviews**: Periodically review the Activity log for unusual patterns

---

## Next Steps

- [Authentication & Security](./security.md) - Security best practices
- [Policy Configuration](./policy-configuration.md) - Set up approval workflows
- [API Reference](../api/reference.md) - Full endpoint documentation
