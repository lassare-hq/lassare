# Creating the Slack app

Lassare sends approval requests to Slack through a Slack app that each company installs into its
workspace with OAuth. If you deploy Lassare yourself, you need to create your own Slack app. The
hosted Lassare app no longer exists.

Use one app per environment (for example "Lassare Dev" and "Lassare").

## 1. Create the app

1. Go to <https://api.slack.com/apps>, then **Create New App** → **From scratch**.
2. Name it and pick a development workspace.

## 2. Bot token scopes

Under **OAuth & Permissions** → **Bot Token Scopes**, add the scopes the portal requests during
installation (`portal/backend/src/api/companies.py`):

| Scope | Used for |
| --- | --- |
| `chat:write` | Posting approval requests |
| `chat:write.public` | Posting to public channels without joining them |
| `channels:read`, `groups:read` | Listing channels for approver setup |
| `im:write`, `im:history` | Direct messages to approvers |
| `users:read`, `users:read.email` | Matching approvers to Slack users |

## 3. Redirect URLs

Under **OAuth & Permissions** → **Redirect URLs**, add:

- `https://<gateway-api-domain>/v1/slack/oauth/callback`
- `https://<portal-api-domain>/v1/integrations/slack/callback/user`

## 4. Interactivity

Under **Interactivity & Shortcuts**, turn interactivity on and set the **Request URL** to the
Lambda function URL of the Slack events handler (`lassare-slack-events-<env>`). This endpoint
receives the Approve, Reject and Reply button clicks.

## 5. Event subscriptions

Under **Event Subscriptions**, turn events on and set the **Request URL** to the Lambda function
URL of the Slack deauthorization handler (`lassare-slack-deauth-<env>`, `src/lambdas/slack_deauth.py`).

Subscribe to the bot events `app_uninstalled` and `tokens_revoked`, so Lassare cleans up when a
workspace removes the app.

The hosted service also accepted typed direct-message replies to `ask` questions through a separate
service that is not part of this repository. With this code, approvers answer through the buttons
and the reply dialog on the message.

## 6. Store the credentials

From **Basic Information** → **App Credentials**:

- Set the **Client ID** as the `slack_client_id` Terraform variable (`portal/infrastructure/*.tfvars`).
  It becomes the `SLACK_CLIENT_ID` environment variable.
- Store the **Client Secret** in AWS Secrets Manager as `lassare/<env>/slack-client-secret`.
- Store the **Signing Secret** as `lassare/<env>/slack-signing-secret`.

Bot tokens are not created by hand. When a company connects Slack from the portal, the OAuth
callback stores that workspace's bot token in Secrets Manager under `lassare/<env>/slack-bot-token-*`.

## 7. Connect a workspace

In the portal, go to **Settings** → **Slack** and connect. Approvers can then be added with Slack
user or channel destinations. See `docs/guides/slack-notifications.md`.
