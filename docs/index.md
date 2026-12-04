# Lassare Documentation

**Last Updated**: 2026-03-06
**Status**: Current

**Human-in-the-Loop Middleware for AI Agents**

!!! info "Preview"
    Lassare is currently in preview. Features and APIs may change before general availability.

---

## Welcome to Lassare

Lassare puts humans in control of AI agents. Two ways to use it:

- **Approval Workflows (SDK)** — Your application calls `pause_for_human()` and blocks until a human approves or rejects. For deployments, payments, data changes, and any high-stakes action. [Get started →](getting-started/quickstart.md#approval-workflows-setup)

- **AI Coding Agents (MCP)** — Your coding agent (Claude Code, Cursor, Copilot, Gemini) asks you questions via Slack DM. You respond from your phone. [Get started →](getting-started/quickstart.md#ai-coding-agent-setup)

---

## Quick Links

<div class="grid cards" markdown>

-   :rocket: **Getting Started**

    ---

    Get up and running in 30 minutes

    [:octicons-arrow-right-24: Getting Started](getting-started/quickstart.md)

-   :material-api: **API Reference**

    ---

    Complete API documentation with examples

    [:octicons-arrow-right-24: API Docs](api/overview.md)

-   :material-code-braces: **SDKs**

    ---

    Python and JavaScript client libraries

    [:octicons-arrow-right-24: SDK Documentation](sdks/python.md)

-   :material-help-circle: **Troubleshooting**

    ---

    Common issues and solutions

    [:octicons-arrow-right-24: Troubleshooting Guide](guides/troubleshooting.md)

</div>

---

## What is Lassare?

Lassare Gateway is a serverless middleware that enables **AI agents to request human approval** before executing sensitive actions like:

- 🚀 Deploying to production
- 💳 Processing payments
- 🗑️ Deleting data
- 📧 Sending communications
- ⚙️ Changing configurations

### Key Features

✅ **Policy-Based Routing**: Configure approver workflows in Portal's Approver Directory

✅ **Multi-Channel Notifications**: Slack, Email, and Microsoft Teams (coming soon)

✅ **Urgency-Based Timeouts**: Critical (15min), Standard (2.5hr), Extended (48hr)

✅ **First-Response-Wins**: Prevents duplicate decisions from multiple approvers

✅ **Decision Callbacks**: Real-time notifications to any endpoint with HMAC signatures (optional)

✅ **Audit Trail**: Immutable logs with PII redaction

✅ **SDK Libraries**: Python and JavaScript for quick integration

---

## Architecture

```mermaid
graph TD
    Agent["AI Agent"] -->|"pause_for_human()"| API["Lassare Gateway"]
    API -->|Notify| Slack["Slack"]
    API -->|Notify| Email["Email"]
    API -->|Notify| Teams["MS Teams"]
    Slack -->|Approve / Reject| API
    Email -->|Approve / Reject| API
    Teams -->|Approve / Reject| API
    API -->|Decision| Agent

    style Agent fill:#7986CB,stroke:#3B48CC,color:#000
    style API fill:#FFB74D,stroke:#FF9900,color:#000
    style Slack fill:#66BB6A,stroke:#388E3C,color:#000
    style Email fill:#66BB6A,stroke:#388E3C,color:#000
    style Teams fill:#66BB6A,stroke:#388E3C,color:#000
```

---

## Example Usage

### Python

```python
from lassare import LassareClient, PauseRequest

client = LassareClient(api_key="lsk_your_api_key")

# Pause for human decision using policy-based routing
response = client.pause_for_human(
    PauseRequest(
        project_id="proj_abc123",
        policy_id="pol_production_deploys",
        payload={"version": "2.0.0", "env": "production"},
        title="Deploy to production",
        description="Deploy version 2.0.0",
    )
)

print(f"Request ID: {response.request_id}")

# Check status
status = client.get_request_status(response.request_id)

if status.status == RequestStatus.APPROVED:
    print("✅ Approved! Continuing deployment...")
    # Continue with deployment
elif status.status == RequestStatus.REJECTED:
    print("❌ Rejected. Aborting deployment.")
    # Abort deployment
```

### JavaScript

```typescript
import { LassareClient } from '@lassare/sdk';

const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

// Pause for human decision using policy-based routing
const response = await client.pauseForHuman({
  projectId: 'proj_abc123',
  policyId: 'pol_production_deploys',
  payload: { version: '2.0.0', env: 'production' },
  title: 'Deploy to production',
  description: 'Deploy version 2.0.0',
});

console.log(`Request ID: ${response.requestId}`);

// Check status
const status = await client.getRequestStatus(response.requestId);

if (status.status === 'approved') {
  console.log('✅ Approved! Continuing deployment...');
  // Continue with deployment
} else if (status.status === 'rejected') {
  console.log('❌ Rejected. Aborting deployment.');
  // Abort deployment
}
```

---

## How It Works

1. **Agent Pauses**: Your AI agent calls `pause_for_human()` and **stops execution, waiting for approval**
2. **Notification Sent**: Approvers receive notification (Email, Slack, or Webhook)
3. **Human Decides**: Approver makes decision (approve/reject)
4. **Agent Resumes**: Your agent receives the decision instantly via WebSocket and continues execution

---

## For AI Coding Agents

Using Claude Code, Cursor, Copilot, or Gemini? Lassare also works as an **MCP tool** that lets your coding agent ask you questions or request permission via Slack DM — no project or policy setup needed.

Your agent calls the `ask` or `approve` tool, you get a Slack message, you respond, and the agent continues.

[:octicons-arrow-right-24: Set up MCP for your coding agent](getting-started/quickstart.md#ai-coding-agent-setup)

[:octicons-mark-github-16: Full agent configs, hooks, and scripts on GitHub](https://github.com/lassare-hq/agent-configs)

---

## Getting Started

Ready to integrate Lassare?

[:octicons-arrow-right-24: Getting Started](getting-started/quickstart.md)

---

## Support

Need help? We're here to assist:

- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub Issues**: [github.com/lassare-hq/docs/issues](https://github.com/lassare-hq/docs/issues)
- **Documentation**: [docs.lassare.com](https://docs.lassare.com)

---

## License

Lassare Gateway is proprietary software. Contact [hello@lassare.com](mailto:hello@lassare.com) for licensing information.
