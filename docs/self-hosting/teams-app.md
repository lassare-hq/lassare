# Creating the Microsoft Teams app

> **Status: unfinished.** Teams support was built but never tested end to end before the service
> was retired. Treat it as a starting point, not a working integration.

## What exists and what doesn't

| Part | State |
| --- | --- |
| Approval cards (Adaptive Cards) sent through the Microsoft Graph API (`src/connectors/teams.py`) | Built |
| Button-click handler with Bot Framework token validation (`src/lambdas/teams_events.py`) | Built, never tested against real Microsoft traffic |
| Portal settings for connecting a Microsoft 365 tenant and adding Teams approvers | Built |
| Teams app manifest (`src/teams-app/`) | Built, never uploaded to a tenant |
| Unit and integration tests for the Teams connector and handler | Not written |
| End-to-end test in a real tenant | Not done |

## 1. Microsoft 365 tenant

You need a Microsoft 365 tenant where you are an administrator. A Microsoft 365 Developer Program
tenant is enough for testing.

## 2. Azure Bot

1. In the Azure Portal, create an **Azure Bot** resource. Let it create a new Microsoft App ID.
2. Under **Configuration**, set the **Messaging endpoint** to the Lambda function URL of
   `lassare-teams-events-<env>` (Terraform output `teams_events_function_url`).
3. Under **Channels**, add **Microsoft Teams**.

## 3. App registration

In **App registrations**, open the app the bot created:

1. **Certificates & secrets**: create a client secret and copy it immediately.
2. **API permissions** → **Microsoft Graph** → **Application permissions**: add
   `Chat.ReadWrite.All` (direct messages), `ChannelMessage.Send` (channel posts) and
   `User.Read.All` (user lookup), then **Grant admin consent**.

## 4. Store the credentials

Create the secret `lassare/<env>/teams-app-credentials` in AWS Secrets Manager:

```json
{
  "client_id": "<Microsoft App ID>",
  "client_secret": "<client secret>",
  "bot_id": "<Microsoft App ID>"
}
```

## 5. Build and install the Teams app

1. In `src/teams-app/manifest.json`, replace `{{MICROSOFT_APP_ID}}` with the App ID.
2. `cd src/teams-app && zip -j lassare-approvals.zip manifest.json color.png outline.png`
3. Upload the ZIP: sideload it in Teams for testing, or add it in the Teams Admin Center.

See `src/teams-app/README.md` for icon requirements and installation details.

## 6. Connect a tenant and test

1. In the portal, go to **Settings** → **Company Settings** → **Microsoft Teams** and connect the tenant.
2. Add an approver with a Teams destination and a policy that uses it.
3. Send a test request with an SDK and check that the card appears and its buttons work.

Step 3 is where the hosted service stopped.
