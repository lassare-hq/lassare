# First deployment

This page lists what has to exist before Lassare runs in a new AWS account. It describes how the
hosted service was set up. A full deployment into an empty account was not repeated before the
project was archived, so expect to fix small things along the way.

## What you don't need

**No seed data.** Terraform creates the DynamoDB tables empty, and the definitions are in
`infrastructure/modules/dynamodb/main.tf` (approval engine) and `portal/infrastructure/dynamodb.tf`
(portal). Everything else is created by use:

- signing up creates the company, its first user and an API key;
- a project without a policy uses the default policy built into the engine;
- approval requests, audit entries and deliveries are written as agents use the API.

## 1. Account-specific values

The Terraform and code refer to the original setup. Before deploying, replace:

- the domain `lassare.com` and its subdomains (`api.`, `portal-api.`, `portal.`, `admin.`, `mcp.`, `ws.`);
- the Terraform state bucket `lassare-terraform-state` and lock table `lassare-terraform-locks` in
  each `backend "s3"` block;
- placeholder IDs such as `123456789012` (AWS account), `us-east-1_XXXXXXXXX` (Cognito pools),
  `YOUR_COGNITO_CLIENT_ID`, `YOUR_TURNSTILE_SITE_KEY` and `YOUR_SLACK_CLIENT_ID`;
- the admin email domains (`@lassare.com`, `@stooj.co`) accepted by
  `portal/backend/scripts/create_admin_user.py` and the admin sign-up checks.

## 2. Terraform state

`infrastructure/backend-config.tf` creates the state bucket and lock table. Apply it once with
local state, then point the other stacks at it.

## 3. Secrets

Create these in AWS Secrets Manager before the first `terraform apply`, replacing `<env>` with
`dev` or `prod`. The portal stack reads several of them as Terraform data sources, so the apply
fails if they are missing.

| Secret | Value | Used by |
| --- | --- | --- |
| `lassare/<env>/jwt-secret` | Random string | Engine API tokens |
| `lassare/<env>/token-encryption-key` | 32 random bytes, base64 (`openssl rand -base64 32`) | Encrypting stored OAuth tokens (portal and WebSocket) |
| `lassare/<env>/vapid-private-key` | Created by `scripts/setup-vapid-keys.py --env <env>` | Browser push notifications |
| `lassare/<env>/internal-secret` | Created by `infrastructure/mcp-lambda` Terraform | MCP service to portal calls |
| `lassare/<env>/turnstile-secret-key` | Cloudflare Turnstile secret | Bot protection on sign-up and public forms |
| `lassare/<env>/slack-client-secret` | From the Slack app | Slack OAuth ([Slack app](slack-app.md)) |
| `lassare/<env>/slack-signing-secret` | From the Slack app | Verifying Slack requests |
| `lassare/<env>/github-amplify-token` | GitHub token with repo access | Amplify builds of the frontend |

If you don't use Slack, `lassare/<env>/slack-client-secret` still has to exist for the portal
Terraform to apply. A placeholder value is enough. `lassare/<env>/teams-app-credentials` is only
needed for Teams ([Teams app](teams-app.md)).

## 4. Order of deployment

1. `infrastructure/github-oidc`: the role CI uses to deploy (only if you deploy from GitHub Actions).
2. `infrastructure/envs/<env>`: approval engine (API Gateway, Lambdas, DynamoDB, queues).
3. `infrastructure/gateway-websocket`: WebSocket API.
4. `infrastructure/mcp-lambda`: MCP service. This also creates `internal-secret`.
5. `portal/infrastructure`: portal API, Cognito pools, portal table and Amplify apps.

Terraform creates most Lambdas with a placeholder package. The real code is built on Linux and
uploaded afterwards. `ci-reference/workflows/` contains the GitHub Actions workflows that did
this; `deploy-gateway.yml`, `deploy-gateway-websocket.yml`, `deploy-portal.yml` and
`deploy-mcp.yml` show exactly how each package was built. Don't build the packages on macOS:
some dependencies have native code.

## 5. Email

Lassare sends email through Amazon SES. Verify your sending domain in SES and request production
access, otherwise SES only delivers to verified addresses.

## 6. First admin user

The admin console uses its own Cognito pool. Create the first admin with:

```bash
python portal/backend/scripts/create_admin_user.py you@yourdomain.com
```

See `portal/backend/docs/admin-user-management.md` for roles.

## 7. Check it works

1. Sign up in the portal and confirm your email.
2. Create a project and an API key.
3. Add an email approver and send a test request with the Python or JavaScript SDK
   ([quickstart](../getting-started/quickstart.md)).
4. Approve it from the email and check that the SDK receives the decision.
