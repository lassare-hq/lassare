# Lassare portal

The portal is where a company sets up Lassare: projects, policies, approvers, team members, API
keys, Slack, Teams and email settings, webhooks, request history and the audit log. It also
contains the internal admin console.

## Layout

```
portal/
├── backend/          FastAPI app, run on AWS Lambda (Mangum)
│   ├── src/api/          REST endpoints
│   ├── src/lambdas/      Cognito triggers and scheduled jobs
│   ├── src/models/       Pydantic models
│   ├── src/repositories/ DynamoDB access
│   └── src/services/     Business logic
├── frontend/         Next.js app (TypeScript, Ant Design 5)
│   └── src/app/          Customer pages, (protected)/*, and the admin console, admin/*
├── infrastructure/   Terraform: API Gateway, Lambdas, Cognito pools, DynamoDB table, Amplify apps
└── tests/            Unit and integration tests
```

## Stack

- **Backend:** Python 3.12, FastAPI, Pydantic, AWS Lambda, Cognito, DynamoDB (single table), SES.
- **Frontend:** Next.js, React, TypeScript, Ant Design 5.

## Authentication

- **Sign-up:** Cognito handles sign-up. The pre-signup trigger creates the company and its first
  user in DynamoDB, and Cognito sends a verification code.
- **Sign-in:** sign-in returns a Cognito access token and refresh token. The pre-token trigger
  adds `company_id`, role and environment access as claims.
- **Admin console:** uses a separate Cognito pool. See `backend/docs/admin-user-management.md`.

## API keys

- Keys look like `lsk_...`, are shown once at creation and are stored as bcrypt hashes.
- The approval engine validates a key by its prefix and then the hash.
- Revoking a key deactivates it, and its history is kept.

## Environment variables

Backend (set by Terraform on the Lambdas):

```bash
ENVIRONMENT=dev
AWS_REGION=us-east-1
PORTAL_TABLE_NAME=lassare-portal-dev
COGNITO_USER_POOL_ID=us-east-1_XXXXXXXXX
COGNITO_CLIENT_ID=YOUR_COGNITO_CLIENT_ID
LOG_LEVEL=INFO
```

Frontend:

```bash
NEXT_PUBLIC_API_URL=https://portal-api.example.com
```

## Development

```bash
# Frontend
cd portal/frontend && npm install && npm run dev

# Backend tests, from the repository root
PYTHONPATH=. pytest portal/backend/tests portal/tests
```

Deployment is covered in `docs/self-hosting/first-deployment.md`.
