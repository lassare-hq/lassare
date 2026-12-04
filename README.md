# Lassare

Human approval for AI agents. An agent pauses before a sensitive action, the right person gets an
approval request in Slack, Microsoft Teams or email, and the agent continues once they approve or
reject it. Every decision is recorded.

Lassare was a hosted service run by Stooj S.r.l. It launched in early 2026 and was retired in
December 2026, when the major agent platforms started shipping approval steps of their own. The
code is published here as-is.

> **Status: archived.** This repository is not maintained and the hosted service is offline.
> Issues and pull requests are not monitored.

## What's in the repository

| Path | What it is |
| --- | --- |
| `src/` | Approval engine (the "gateway"): REST and WebSocket API for agents, approval policies, escalation and timeouts, notification connectors (Slack, Teams, email, webhooks), audit log |
| `portal/` | Customer portal: Next.js frontend and FastAPI backend for projects, policies, approvers, teams and API keys, plus its Terraform |
| `sdk/python`, `sdk/javascript` | Client SDKs for the approval API |
| `sdk/mcp-*` | MCP server exposing an `ask` tool, so coding agents can ask a person a question and wait for the answer |
| `agent-prompts/` | Hooks and commands for Claude Code, GitHub Copilot, Cursor and Gemini CLI |
| `infrastructure/` | Terraform for the AWS deployment (Lambda, API Gateway, DynamoDB, Cognito, SES) |
| `docs/` | User documentation (MkDocs) and self-hosting guides |
| `ci-reference/workflows/` | The GitHub Actions workflows that built and deployed the service, kept for reference (not active) |
| `tests/` | Unit, integration and performance tests for the approval engine |

## How it works

1. An agent calls the API (or the MCP `ask` tool) with what it wants to do and why.
2. The approval engine looks up the project's policy and resolves who should decide.
3. Approvers get an interactive message in Slack or Teams, or an email.
4. The first valid response wins. Reminders and escalation run if nobody answers in time.
5. The agent receives the decision over WebSocket, by polling, or through a callback URL.

## Integration status

| Channel | State |
| --- | --- |
| Slack | Shipped in the hosted service |
| Email | Shipped in the hosted service |
| Webhooks (system approvers) | Shipped in the hosted service |
| MCP `ask` tool and agent hooks | Shipped in the hosted service |
| Microsoft Teams | Built, never tested end to end ([details](docs/self-hosting/teams-app.md)) |

## Running it

The system was built to run on AWS and is deployed with Terraform (`infrastructure/`,
`portal/infrastructure/`). Expect to adapt account-specific settings, domains and secrets before
deploying it yourself. There is no single-command local setup.

Start with [First deployment](docs/self-hosting/first-deployment.md): the secrets, order of deployment and
first admin user. For chat approvals you also need your own apps: see
[Creating the Slack app](docs/self-hosting/slack-app.md) and
[Creating the Microsoft Teams app](docs/self-hosting/teams-app.md).

To run the engine's unit tests:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest tests/unit
```

Portal backend tests run from the repository root with `PYTHONPATH=. pytest portal/backend/tests`.
Some engine tests fail against current dependency versions; they were not updated before archiving.

## License

Apache License 2.0 (see `LICENSE`), except `agent-prompts/` and `sdk/javascript/`, which are MIT
licensed, as they were when first published.

"Lassare" is a registered EU trade mark of Stooj S.r.l. (EUTM 019337238). See `TRADEMARK.md`.
