# Getting Started

**Last Updated**: 2026-03-06
**Status**: Current

!!! info "Preview"
    Lassare is currently in preview. Features and APIs may change before general availability.

---

Lassare adds human decision checkpoints to AI agents and applications. There are two ways to use it depending on your use case.

---

## Choose Your Path

### Approval Workflows (SDK)

For **applications and autonomous agents** that need human approval before taking action — deployments, payments, data changes, or any high-stakes operation.

- Your agent calls `pause_for_human()` and **blocks until a human decides**
- Approvers get notified via Slack, Email, or external systems
- Full audit trail, escalation policies, and timeout management
- **Go to**: [Approval Workflows Setup](#approval-workflows-setup)

### AI Coding Agents (MCP)

For **AI coding agents** like Claude Code, Cursor, Copilot, or Gemini that need to ask you questions or get permission while working.

- Questions and permission requests delivered to your **Slack DM**
- Respond from your phone or desktop — your agent waits for your answer
- No project or policy setup needed — just API key + Slack
- **Go to**: [AI Coding Agent Setup](#ai-coding-agent-setup)

---

## Approval Workflows Setup

This path sets up policy-based approval workflows for your applications. The Portal includes a **guided onboarding checklist** that tracks your progress through these steps.

### Step 1: Create Your Account

Sign up at [portal.lassare.com](https://portal.lassare.com). After signing in, you'll see the onboarding checklist on your dashboard.

### Step 2: Create a Project

Projects organize your approval workflows. Each project can have its own policies, approvers, and API keys.

1. From the dashboard, click **Create Project** (or navigate to **Projects** > **Create**)
2. Give it a name (e.g., "Payment Processing", "Deployments")
3. Add an optional description

### Step 3: Add Approvers

Approvers are the people (or systems) who review and decide on requests. Lassare has two approver types:

**Person Approvers** — humans notified via:

- **Slack** — interactive approve/reject buttons in DM or channel
- **Email** — approval link sent to their inbox
- Both channels can be configured for redundancy

**System Approvers (Webhook)** — external systems like ServiceNow or Jira that receive requests via webhook, run their own workflow, and call back with a decision.

To add approvers:

1. Navigate to **Approvers** > **Add Approver**
2. Choose **Person** or **System (Webhook)**
3. Configure their notification channel(s)
4. For Slack approvers: your company's Slack workspace must be connected first (Settings > Company)

### Step 4: Create an Approval Policy

Policies define **who** gets notified and **how** for each type of request.

1. Navigate to **Projects** > Your Project > **Policies**
2. Click **Create Policy**
3. Select approvers from your Approver Directory
4. Set the default urgency (determines timeout):
    - **Critical**: 15 minutes (trading, incidents)
    - **Standard**: 2.5 hours (routine approvals)
    - **Extended**: 48 hours (strategic decisions)
5. Optionally configure escalation approvers (notified if primary doesn't respond)
6. Save and note the `policy_id` (e.g., `pol_xyz789`)

> **Urgency is a policy setting.** Each policy has a default urgency configured in the Portal. Your SDK calls use the policy's default automatically. You can override it per-request when needed (e.g., `urgency=Urgency.CRITICAL` for an emergency), but normally you don't need to.

**Tip**: If you only need one approval flow per project, set it as the default policy. Then you can omit `policy_id` in your SDK calls.

### Step 5: Generate an API Key

1. Navigate to **Settings** > **API Keys**
2. Click **Generate API Key**
3. Copy and save the key (format: `lsk_...`) — it won't be shown again

### Step 6: Install the SDK and Send Your First Request

=== "Python"

    ```bash
    pip install lassare
    ```

    ```python
    from lassare import LassareClient, PauseRequest, RequestStatus

    client = LassareClient(api_key="lsk_your_api_key")

    with client:
        # This BLOCKS until a human approves, rejects, or it expires
        decision = client.pause_for_human(
            PauseRequest(
                project_id="proj_abc123",
                policy_id="pol_xyz789",   # Optional if default policy is set
                payload={
                    "action": "deploy_to_production",
                    "version": "2.0.0",
                },
                title="Deploy to Production?",
                # Urgency uses the policy's default (configured in Portal).
                # Override with: urgency=Urgency.CRITICAL
            )
        )

        # Code only reaches here AFTER human decision
        if decision.status == RequestStatus.APPROVED:
            print(f"Approved by {decision.decided_by}")
            deploy()
        elif decision.status == RequestStatus.REJECTED:
            print(f"Rejected: {decision.comment}")
        else:  # EXPIRED
            print("No decision in time")
    ```

=== "JavaScript"

    ```bash
    npm install @lassare/sdk
    ```

    ```typescript
    import { LassareClient, RequestStatus } from '@lassare/sdk';

    const client = new LassareClient({ apiKey: 'lsk_your_api_key' });
    await client.connect();

    try {
        // This BLOCKS until a human approves, rejects, or it expires
        const decision = await client.pauseForHuman({
            projectId: 'proj_abc123',
            policyId: 'pol_xyz789',   // Optional if default policy is set
            payload: {
                action: 'deploy_to_production',
                version: '2.0.0',
            },
            title: 'Deploy to Production?',
            // Urgency uses the policy's default (configured in Portal).
            // Override with: urgency: Urgency.CRITICAL
        });

        // Code only reaches here AFTER human decision
        if (decision.status === RequestStatus.APPROVED) {
            console.log(`Approved by ${decision.decidedBy}`);
            await deploy();
        } else if (decision.status === RequestStatus.REJECTED) {
            console.log(`Rejected: ${decision.comment}`);
        } else { // EXPIRED
            console.log('No decision in time');
        }
    } finally {
        await client.disconnect();
    }
    ```

Your approvers will receive a notification. Once they approve or reject, the SDK returns the decision and your code continues.

### What Happens Behind the Scenes

1. The SDK opens a WebSocket connection to the Lassare Gateway
2. Your request is routed to the approvers defined in the policy
3. Approvers are notified via Slack, Email, or Webhook
4. When an approver clicks Approve or Reject, the decision is delivered to your SDK instantly (< 100ms)
5. If no one responds, the request expires based on the urgency timeout

### Error Handling

=== "Python"

    ```python
    from lassare import LassareClient, PauseRequest, DecisionTimeoutError
    from lassare.websocket_client import WebSocketError, AuthenticationError

    client = LassareClient(api_key="lsk_your_api_key")

    try:
        with client:
            decision = client.pause_for_human(
                PauseRequest(
                    project_id="proj_abc123",
                    payload={"action": "deploy"},
                    title="Deploy?",
                ),
                timeout=300  # 5-minute SDK timeout
            )
    except AuthenticationError:
        print("Invalid API key")
    except DecisionTimeoutError:
        print("SDK timeout — no decision received")
    except WebSocketError as e:
        print(f"Connection error: {e}")
    ```

=== "JavaScript"

    ```typescript
    import {
        LassareClient, DecisionTimeoutError,
        AuthenticationError, LassareError, Urgency
    } from '@lassare/sdk';

    const client = new LassareClient({ apiKey: 'lsk_your_api_key' });

    try {
        await client.connect();
        const decision = await client.pauseForHuman({
            projectId: 'proj_abc123',
            payload: { action: 'deploy' },
            title: 'Deploy?',
        }, 300000); // 5-minute SDK timeout (ms)
    } catch (error) {
        if (error instanceof AuthenticationError) {
            console.error('Invalid API key');
        } else if (error instanceof DecisionTimeoutError) {
            console.error('SDK timeout');
        } else if (error instanceof LassareError) {
            console.error('Connection error:', error.message);
        }
    } finally {
        await client.disconnect();
    }
    ```

### Next Steps

- [Python SDK Reference](../sdks/python.md) — full SDK documentation
- [JavaScript SDK Reference](../sdks/javascript.md) — full SDK documentation
- [Policy Configuration](../guides/policy-configuration.md) — advanced policy setup
- [Slack Notifications](../guides/slack-notifications.md) — configure Slack integration
- [Email Notifications](../guides/email-notifications.md) — configure email notifications
- [Decision Callbacks](../guides/webhooks.md) — optional async notifications
- [API Reference](../api/reference.md) — complete reference

---

## AI Coding Agent Setup

This path sets up the **MCP ask tool** so your AI coding agent can ask you questions via Slack DM. No project or policy configuration needed.

### Step 1: Create Your Account

Sign up at [portal.lassare.com](https://portal.lassare.com).

### Step 2: Open Developer Setup

Navigate to [portal.lassare.com/developer-setup](https://portal.lassare.com/developer-setup). This page guides you through the entire setup.

### Step 3: Create Your API Key

Click **Create API Key**. Copy and save it — it won't be shown again.

### Step 4: Connect Slack

Your company's Slack workspace needs the Lassare bot installed:

- **If you're an admin**: The setup page lets you install it directly
- **If you're not an admin**: Ask your company admin to connect Slack in Settings > Company

Then click **Verify Slack Connection** to link your Slack account.

### Step 5: Configure Your Agent

Select your AI coding agent from the dropdown. You'll get a ready-to-use MCP configuration snippet.

| Agent | Config Location |
|-------|----------------|
| Claude Code | `.mcp.json` (project root) |
| Cursor | `.cursor/mcp.json` |
| GitHub Copilot | `.vscode/mcp.json` |
| Gemini | Download config from Portal |

**Example** (Claude Code):

```json
{
  "mcpServers": {
    "lassare": {
      "type": "http",
      "url": "https://mcp.lassare.com",
      "timeout": 900000,
      "headers": {
        "Authorization": "Bearer YOUR_API_KEY"
      }
    }
  }
}
```

Replace `YOUR_API_KEY` with your API key from Step 3.

> The `timeout: 900000` (15 minutes) is required so the tool can wait for your response.

### Step 6: Test It

Ask your agent to use the ask tool:

```
Use the ask tool to ask me what color theme I prefer.
```

You should receive a Slack DM with the question. Type your answer and click Submit — your agent receives it and continues.

### MCP Tools

| Tool | Purpose | Response |
|------|---------|----------|
| **ask** | Freeform questions | Text input |
| **approve** | Permission requests | Approve/Deny buttons |

Both deliver messages to your Slack DM so you can respond from your phone.

### Next Steps

- [Agent Configs on GitHub](https://github.com/lassare-hq/agent-configs) — complete configs, hooks, and scripts for each agent
- [MCP Tools Guide](../guides/mcp-ask-tool.md) — full setup details, slash commands, inline mode
- [Troubleshooting](../guides/troubleshooting.md) — common issues
