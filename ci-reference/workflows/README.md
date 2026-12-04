# GitHub Actions Workflows

> These are the workflows the hosted service used. They are kept here for reference, outside
> `.github/`, so they don't run. See `docs/self-hosting/first-deployment.md`.

**Last Updated**: 2026-01-30
**Status**: Current

---

## Workflow Overview

### Active Workflows

| Workflow | Purpose | Triggers | Environment Support |
|----------|---------|----------|---------------------|
| **test-all-features.yml** | Lint & test all features | Push to main, PRs | N/A |
| **deploy-gateway.yml** | Deploy Gateway Lambda | Push to `src/**`, manual, version tags | dev, production |
| **deploy-gateway-websocket.yml** | Deploy Gateway WebSocket | Push to WebSocket paths, manual | dev, production |
| **deploy-gateway-infrastructure.yml** | Gateway Terraform (`infrastructure/envs/`) | Push to `infrastructure/**`, manual | dev, staging, prod |
| **deploy-portal.yml** | Deploy Portal backend | Push to `portal/**`, manual | dev, prod |
| **deploy-infrastructure.yml** | Portal Terraform (`portal/infrastructure/`) | Push to `portal/infrastructure/**`, manual | dev, staging, prod |
| **deploy-mcp.yml** | Deploy MCP Service | Push to `sdk/mcp-lambda/**`, manual | dev, prod |
| **generate-assets.yml** | Generate brand assets | Push (dev), manual (prod) | dev, prod |
| **validate-infrastructure.yml** | PR validation for Portal infra | PRs to main | N/A |
| **release.yml** | One-click production release | Manual only | production |

### Disabled/Orphaned Workflows (in GitHub, not in repo)

These workflows show in GitHub but their files were deleted. They've been disabled via `gh workflow disable`:

- Deploy Lambda Functions (Production) - replaced by release.yml
- Deploy MCP Streaming Test - test workflow, removed
- Deploy Website Ask - Amplify auto-deploys
- Deploy Website - Amplify auto-deploys

---

## Architecture

### Deployment Strategy

```
┌─────────────────────────────────────────────────────────────────┐
│ Push to main                                                     │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ test-all-features.yml (ALWAYS runs)                             │
│   - Lint Gateway, Portal, Chatbot                               │
│   - Run unit tests                                              │
│   - Run integration tests                                       │
└─────────────────────────────────────────────────────────────────┘
                              ↓
        Path filters determine which deploy workflows run:
                              ↓
    ┌──────────────────┬──────────────────┬──────────────────┐
    │ src/**           │ portal/**        │ sdk/mcp-**       │
    ↓                  ↓                  ↓
┌──────────────┐  ┌──────────────┐  ┌──────────────┐
│ deploy-      │  │ deploy-      │  │ deploy-      │
│ gateway.yml  │  │ portal.yml   │  │ mcp.yml      │
└──────────────┘  └──────────────┘  └──────────────┘
```

### Production Deployment

**Option 1: One-click release (recommended)**
```bash
gh workflow run release.yml -f version=v1.0.0
```

**Option 2: Individual workflow triggers**
```bash
gh workflow run deploy-gateway.yml -f environment=production
gh workflow run deploy-portal.yml -f environment=prod
```

---

## Workflows by Feature

### Gateway

| Workflow | What it deploys |
|----------|----------------|
| deploy-gateway.yml | API Lambda, notification worker, Slack handlers |
| deploy-gateway-websocket.yml | WebSocket connect/disconnect/default handlers |
| deploy-gateway-infrastructure.yml | Gateway Terraform (DynamoDB, API Gateway, etc.) |

### Portal

| Workflow | What it deploys |
|----------|----------------|
| deploy-portal.yml | Portal API Lambda, Cognito triggers, scheduled Lambdas |
| deploy-infrastructure.yml | Portal Terraform (Cognito, DynamoDB, Amplify, etc.) |

### MCP

| Workflow | What it deploys |
|----------|----------------|
| deploy-mcp.yml | MCP Lambda function |

### Ask Launch

Handled by:
- **Portal**: deploy-portal.yml (portal-ask-dev uses same backend)
- **Website-Ask**: Amplify auto-deploy from main branch
- **Infrastructure**: deploy-infrastructure.yml (creates Amplify apps)

---

## Environment Configuration

### GitHub Environments

| Environment | Used by | Purpose |
|-------------|---------|---------|
| dev | All workflows (default) | Development deployment |
| production | All production deployments | Production environment |
| staging | Infrastructure workflows | Staging (if needed) |

### Required Secrets

| Secret | Purpose |
|--------|---------|
| AWS_ACCESS_KEY_ID | AWS authentication |
| AWS_SECRET_ACCESS_KEY | AWS authentication |
| DEV_TEST_API_KEY | Smoke test authentication |

### Environment Variables (per environment)

See `release.yml` summary section or GitHub Environment settings for full list.

---

## Common Operations

### Deploy to dev (automatic)
```bash
git push origin main
# Relevant workflows trigger based on changed paths
```

### Deploy to production (manual)
```bash
# Full release
gh workflow run release.yml -f version=v1.0.0

# Or individual components
gh workflow run deploy-gateway.yml -f environment=production
gh workflow run deploy-portal.yml -f environment=prod
```

### Skip tests (emergency only)
```bash
gh workflow run deploy-portal.yml -f environment=dev -f skip_tests=true
```

### Validate infrastructure (manual)
```bash
gh workflow run validate-infrastructure.yml
```

---

## Troubleshooting

### Workflow didn't trigger

Check path filters in the workflow file. Common patterns:
- Gateway: `src/**`, `requirements.txt`, `template.yaml`
- Portal: `portal/**`
- Infrastructure: `portal/infrastructure/**` or `infrastructure/**`

### Smoke tests failing

1. Check CloudWatch logs for the deployed Lambda
2. Verify environment variables are set
3. Check IAM permissions
4. Ensure API Gateway/Lambda integration is correct

### Orphaned workflows showing in GitHub

Workflows deleted from repo still appear in GitHub. Disable them:
```bash
gh workflow disable "Workflow Name"
```

---

## File Inventory

```
.github/workflows/
├── deploy-gateway-infrastructure.yml # Gateway Terraform
├── deploy-gateway-websocket.yml    # Gateway WebSocket
├── deploy-gateway.yml              # Gateway Lambda
├── deploy-infrastructure.yml       # Portal Terraform
├── deploy-mcp.yml                  # MCP Service
├── deploy-portal.yml               # Portal backend
├── generate-assets.yml             # Brand assets
├── README.md                       # This file
├── release.yml                     # Production release orchestrator
├── test-all-features.yml           # Tests (always runs)
└── validate-infrastructure.yml     # PR validation
```
