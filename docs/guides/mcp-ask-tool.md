# MCP Tools Setup (Ask & Approve)

**Last Updated**: 2026-12-04
**Status**: Current

---

Lassare provides two MCP tools for AI coding agents:

| Tool | Purpose | Response |
|------|---------|----------|
| **ask** | Freeform questions | Text input |
| **approve** | Permission requests | Approve/Deny buttons |

Both tools deliver messages via Slack DM, so you can respond from your phone.

## Ask Tool

The **ask tool** allows AI coding agents to ask you questions and wait for your response.

**Maximum wait time**: 15 minutes. For longer waits or approval workflows, use the SDK directly (blocks via WebSocket with no timeout limit).

> **Best Practice**: Keep `question` short (<100 chars for best Slack display). Put detailed context, code snippets, or background information in the `context` field.

## Supported AI Coding Agents

| Agent | MCP Support | Setup Method |
|-------|-------------|--------------|
| **Claude Code** | Full | Download config or copy snippet |
| **Cursor** | Full | Download config |
| **GitHub Copilot** | Full | Instructions provided |
| **Gemini** | Varies | Instructions provided |
| **Other agents** | Varies | [Generic config](https://github.com/lassare-hq/agent-configs/tree/main/other) |

## Prerequisites

1. **Lassare Account**: Sign up at [portal.lassare.com](https://portal.lassare.com)
2. **Slack Workspace**: Your workspace admin must connect Slack (Portal → Settings → Company)
3. **API Key**: Generate a personal API key in Portal → Settings → API Keys

## Quick Setup (All Agents)

The fastest way to get started:

1. Go to [portal.lassare.com/developer-setup](https://portal.lassare.com/developer-setup)
2. Complete Steps 1-2 (API Key + Slack)
3. In Step 3, select your AI coding agent from the dropdown
4. Click **Download** to get a pre-configured zip file
5. Extract the zip to your project root
6. Replace `YOUR_API_KEY` with your personal API key

The zip includes:
- MCP server configuration in the correct format for your agent
- Slash commands or rules for toggling between Slack/inline mode
- Setup instructions

## Manual Setup by Agent

### Claude Code

Add to `.mcp.json` in your project root:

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

Replace `YOUR_API_KEY` with your personal API key from [portal.lassare.com/developer-setup](https://portal.lassare.com/developer-setup).

> **Important**: The `timeout: 900000` (15 minutes) is required for the ask tool to wait for human responses.

### Cursor

Add to `.cursor/mcp.json`:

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

### GitHub Copilot

Add to `.vscode/mcp.json` in your workspace:

```json
{
  "inputs": [
    {
      "type": "promptString",
      "id": "lassare-api-key",
      "description": "Lassare API key (from portal.lassare.com → Agent Setup)",
      "password": true
    }
  ],
  "servers": {
    "lassare": {
      "type": "sse",
      "url": "https://mcp.lassare.com/mcp",
      "headers": {
        "Authorization": "Bearer ${input:lassare-api-key}"
      }
    }
  }
}
```

> **Note**: MCP support requires VS Code 1.109+ with GitHub Copilot. The API key will be prompted securely on first use.

### Gemini

Download the config from the Portal and follow the included instructions. Configuration location varies by environment (IDX, AI Studio, etc.).

### Other Agents

Lassare works with any MCP-compatible agent. See the [generic config on GitHub](https://github.com/lassare-hq/agent-configs/tree/main/other) for a starting point.

## Test the Connection

Ask Claude to use the ask tool:

```
Use the ask tool to ask me what color theme I prefer for the UI.
```

You should receive a Slack DM with the question.

## How to Respond

When you receive a question in Slack:

1. The message includes a **text input field** where you type your response
2. Click the **Submit** button to send your answer
3. The message updates to show "✓ Answer sent"
4. Your AI agent receives the answer and continues working

This works from both desktop and mobile Slack apps.

## Slack vs Inline Mode

By default, questions go to your Slack DM. When you're at your laptop, you can switch to **inline mode** where questions are asked directly in the conversation.

### Mode Commands

Use these Claude Code slash commands:

- **`/lassare-slack`** - Switch to Slack mode (questions sent to your Slack DM)
- **`/lassare-inline`** - Switch to inline mode (questions asked directly in conversation)
- **`/lassare-slack-status`** - Show current mode

### How It Works

| Mode | Behavior | Use When |
|------|----------|----------|
| **Slack** (default) | Questions sent to Slack DM | Away from laptop, on mobile |
| **Inline** | Questions asked directly in conversation | At your laptop, want faster responses |

When inline mode is enabled (`LASSARE_INLINE_MODE=true`), the AI will ask questions directly instead of using the MCP ask tool.

## Portal Setup (Developer Quick Setup)

The Portal provides a wizard at [portal.lassare.com/developer-setup](https://portal.lassare.com/developer-setup) to help you set up the ask tool:

1. **Verify Slack**: Confirm your workspace has the Lassare bot installed
2. **Create API Key**: Generate a personal API key for MCP authentication
3. **Copy Config**: Get a ready-to-use MCP configuration snippet

The wizard shows your setup progress and provides the exact config to paste into Claude Code.

**Note**: Questions are sent via the Lassare bot to your Slack DM. You'll receive notifications on mobile and desktop.

**Tip**: Use `/lassare-inline` in Claude Code to switch to inline mode when you're at your laptop, or `/lassare-slack` to switch back.

## Agent Setup Prompts (Optional)

To make your AI agent automatically use the ask tool for questions, add a prompt to your agent's configuration file. This is **optional but recommended**.

The Portal zip download includes a `lassare-setup-prompt.md` file with a ready-to-use prompt for your agent. Add its content to your agent's rules file:

| Agent | Rules File |
|-------|------------|
| Claude Code | `CLAUDE.md` |
| Cursor | `.cursorrules` |
| GitHub Copilot | `.github/copilot-instructions.md` |
| Gemini | `.gemini/GEMINI.md` |

### Example Prompt (Claude Code)

Add this to your project's `CLAUDE.md`:

```markdown
## Lassare MCP Integration

When you need to ask me a question, get clarification, or need a decision:

1. **Use the `mcp__lassare__ask` tool** instead of asking directly
2. Questions go to my Slack DM - I can respond from my phone
3. Keep the question short (<100 chars), put details in `context`

**Example:**
- question: "Redis or PostgreSQL for session cache?"
- context: "Building auth. Redis faster but adds infra. PostgreSQL already in use."

**Commands:**
- `/lassare-slack` - Switch to Slack mode
- `/lassare-inline` - Switch to inline mode
- `/lassare-slack-status` - Check current mode
```

**Customize as needed**: Adjust when you want Slack questions vs inline questions based on your workflow.

## Troubleshooting

### Not receiving Slack messages?

1. Verify the Lassare bot is installed in your workspace (ask your admin if unsure)
2. Check your Slack notification settings allow DMs from apps
3. Verify your API key is valid and not expired in Portal → Settings → API Keys

### Want faster responses when at laptop?

Run `/lassare-inline` in Claude Code to switch to inline mode.

### Character limits

All fields are limited to **3,000 characters** (Slack's text block limit):

| Field | Max Length |
|-------|------------|
| `question` | 3,000 chars |
| `context` | 3,000 chars |
| `answer` | 3,000 chars |

### Questions timing out?

Maximum timeout is 15 minutes (Lambda execution limit). Ensure your MCP config includes `"timeout": 900000`. For longer waits or approval workflows, use the SDK directly - it blocks via WebSocket with no timeout limit.

---

## Approve Tool

The **approve tool** is designed for permission requests where only a yes/no decision is needed. Instead of a text input, it shows Approve and Deny buttons.

### Use Case: Permission Hooks

The approve tool is ideal for Claude Code permission hooks - when Claude needs approval before running a command:

```
Claude: "I need to run: rm -rf /tmp/build"
[Slack notification arrives with Approve/Deny buttons]
You: [Click Approve]
Claude: [Runs the command]
```

### How to Respond

When you receive a permission request in Slack:

1. The message shows the action requiring approval
2. Click **Approve** to allow the action, or **Deny** to reject it
3. The message is deleted immediately after your decision
4. Your AI agent receives the decision and continues (or asks what to do instead if denied)

### Approve Tool Schema

```json
{
  "action": "The action requiring approval (max 500 chars)",
  "context": "Additional context about the action (optional, max 3000 chars)"
}
```

> **Best Practice**: Keep `action` short and descriptive (<100 chars for best Slack display). Put detailed information like file paths, command arguments, or reasoning in the `context` field.

**Example:**
```json
{
  "action": "Delete build artifacts",
  "context": "Running: rm -rf /tmp/build-cache\nThis clears 2.3GB of stale build files from the CI cache directory."
}
```

### Response Format

```json
{
  "approved": true,
  "decided_by": "@username",
  "decided_at": "2026-01-26T10:30:00Z"
}
```

Or on denial:

```json
{
  "approved": false,
  "decided_by": "@username",
  "decided_at": "2026-01-26T10:30:00Z"
}
```

### Approve vs Ask

| Aspect | Ask | Approve |
|--------|-----|---------|
| Input | Text input + Submit | Approve/Deny buttons |
| Response | Your typed text | Boolean (approved: true/false) |
| Use case | Questions, clarifications | Permission requests |
| Message cleanup | Configurable (see below) | Always deleted immediately |

---

## Privacy Notice

**Questions and answers are ephemeral.**

- Deleted immediately after delivery to your AI agent
- No storage, logging, or retention of question/answer content
- Only aggregate metrics collected (counts, latency) for monitoring

This is by design for developer privacy. For approval workflows requiring audit trails, use the SDK's `pause_for_human()` method instead.

### Slack Message Cleanup (Ask Tool Only)

After you answer a question from the **ask** tool, the Slack DM message can be automatically deleted. Configure this in **Developer Setup → Message Cleanup**:

| Option | Behavior |
|--------|----------|
| **After 24 hours** (default) | Deleted 24 hours after you answer |
| **After 1 hour** | Deleted 1 hour after you answer |
| **Immediately** | Deleted right after you answer |
| **Never** | Message stays in your DM history |

This keeps your Slack DM clean while preserving messages if you need to reference them.

> **Note**: This setting applies only to the **ask** tool. The **approve** tool always deletes messages immediately after you click Approve or Deny.

---

## Next Steps

- [Slack Notifications Guide](./slack-notifications.md) - Configure Slack integration
- [API Reference](../api/reference.md) - Full API documentation
- [Troubleshooting](./troubleshooting.md) - Common issues and solutions
