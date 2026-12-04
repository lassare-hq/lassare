# Admin User Management

Guide for creating and managing Lassare admin users in the admin Cognito pool.

## Table of Contents

- [Creating Admin Users](#creating-admin-users)
- [Admin Roles](#admin-roles)
- [Security Requirements](#security-requirements)
- [Troubleshooting](#troubleshooting)

## Creating Admin Users

### Method 1: Automated Script (Recommended)

Use the provided Python script to create admin users with automatic role assignment:

```bash
# Create superadmin (default)
python portal/backend/scripts/create_admin_user.py admin@lassare.com

# Create operator
python portal/backend/scripts/create_admin_user.py operator@lassare.com --role operator

# Create viewer
python portal/backend/scripts/create_admin_user.py viewer@example.com --role viewer

# List available roles
python portal/backend/scripts/create_admin_user.py --list-roles
```

**Script Features:**
- ✅ Creates user and assigns role atomically (prevents role-less admins)
- ✅ Validates email domain (@lassare.com or @stooj.co only)
- ✅ Sends temporary password via email
- ✅ Verifies role assignment after creation
- ✅ Provides clear error messages

### Method 2: Manual AWS CLI (Not Recommended)

If you must create users manually, **ALWAYS** assign a role immediately:

```bash
# Step 1: Create user
aws cognito-idp admin-create-user \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username admin@lassare.com \
  --user-attributes \
    Name=email,Value=admin@lassare.com \
    Name=email_verified,Value=true \
  --desired-delivery-mediums EMAIL

# Step 2: IMMEDIATELY assign role (CRITICAL!)
aws cognito-idp admin-add-user-to-group \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME_FROM_STEP_1> \
  --group-name superadmin

# Step 3: Verify role assignment
aws cognito-idp admin-list-groups-for-user \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME_FROM_STEP_1>
```

**⚠️ WARNING**: If you skip Step 2, the admin user will NOT be able to log in. They will get a 403 error: "Admin account not fully configured. No roles assigned."

## Admin Roles

### Role Hierarchy

1. **viewer** (read-only):
   - View companies and details
   - View DLQ entries
   - View activity logs
   - View audit logs
   - **CANNOT**: modify data, suspend accounts

2. **operator** (operational admin):
   - All viewer permissions
   - Retry DLQ entries
   - Purge DLQ entries
   - Suspend/unsuspend companies
   - Reset circuit breakers
   - **CANNOT**: manage admin users, change permissions

3. **superadmin** (full admin):
   - All operator permissions
   - Manage admin users (create, delete, change roles)
   - Configure system-wide settings
   - Access audit trail of all actions
   - Override any permission check

### Role Assignment

Roles are managed via **Cognito User Pool Groups**:

```bash
# List all admin groups
aws cognito-idp list-groups \
  --user-pool-id us-east-1_XXXXXXXXX

# Assign role to existing user
aws cognito-idp admin-add-user-to-group \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME> \
  --group-name superadmin

# Remove role from user
aws cognito-idp admin-remove-user-from-group \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME> \
  --group-name viewer

# Check user's current roles
aws cognito-idp admin-list-groups-for-user \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME>
```

**Note**: Users can have multiple roles, but best practice is to assign ONE role that matches their responsibility level.

## Security Requirements

### Email Domain Validation

Admin users **MUST** use one of these email domains:
- `@lassare.com` (official company domain)
- `@stooj.co` (development/testing domain)

Tokens from other domains will be rejected with HTTP 403.

### Multi-Factor Authentication (MFA)

- **Enforced**: All admin users MUST enable MFA on first login
- **Type**: TOTP (Time-based One-Time Password) via authenticator app
- **Setup**: User receives temporary password → changes password → sets up MFA

### Token Lifecycle & Session Management

Admin authentication uses Cognito JWT tokens with automatic refresh:

| Token Type | Validity | Purpose |
|------------|----------|---------|
| ID Token | 60 minutes | API authentication (sent in `Authorization` header) |
| Access Token | 60 minutes | Cognito operations (logout, user info) |
| Refresh Token | 7 days | Silent token renewal without MFA |

**How it works:**
1. **Initial login**: User authenticates with email + password + MFA → receives all 3 tokens
2. **During session**: Frontend checks token expiry before each API call
3. **Token expiring**: If ID token expires in <5 minutes, frontend calls `/admin/auth/refresh`
4. **Refresh succeeds**: New ID/Access tokens issued, user continues seamlessly
5. **Refresh fails** (after 7 days): User redirected to login page for full re-authentication with MFA

**Security benefits:**
- Short-lived access tokens (60 min) limit damage from token theft
- Automatic refresh provides seamless UX without constant MFA prompts
- MFA still required weekly (when refresh token expires) or on new device
- Logout invalidates refresh token, requiring full re-authentication

**API Endpoints:**
- `POST /admin/auth/login` - Initial authentication (returns all tokens)
- `POST /admin/auth/refresh` - Silent token renewal (no MFA required)
- `POST /admin/auth/logout` - Invalidate tokens (requires re-login with MFA)

### Role-Based Access Control (RBAC)

- All admin endpoints require authentication (`get_admin_user` dependency)
- Most endpoints require specific roles (`require_admin_role` dependency)
- Role checks use hierarchical permissions (superadmin > operator > viewer)
- Missing roles = HTTP 403 with helpful error message

### Audit Logging

All admin actions are logged to CloudWatch and DynamoDB audit log:
- Login/logout events
- Role assignments/changes
- Company suspensions
- DLQ operations
- Circuit breaker resets

## Troubleshooting

### Issue: Admin User Cannot Log In (HTTP 403)

**Symptom**: User can authenticate but immediately gets logged out or sees 403 error.

**Cause**: Admin user has no roles assigned (`cognito:groups` is empty).

**Solution**:
```bash
# Check if user has roles
aws cognito-idp admin-list-groups-for-user \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME>

# If empty, assign superadmin role
aws cognito-idp admin-add-user-to-group \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME> \
  --group-name superadmin

# User must log out and log back in to get new token with roles
```

### Issue: "Invalid token: Invalid audience"

**Symptom**: CloudWatch logs show "Invalid token: Invalid audience".

**Cause**: JWT library trying to verify audience claim on ID tokens.

**Solution**: Already fixed in `admin_auth.py` line 150 with `"verify_aud": False`.

### Issue: "Validation error: 1 fields invalid"

**Symptom**: HTTP 422 error after successful authentication.

**Cause**: Multiple possible causes (check CloudWatch logs for `field_errors`).

**Debug Steps**:
1. Check CloudWatch logs: `aws logs tail /aws/lambda/lassare-portal-api-dev --since 5m`
2. Look for `field_errors` in validation error logs
3. Common causes:
   - Missing required query parameter
   - Invalid request body format
   - Database query returning unexpected data

### Issue: Admin User Already Exists

**Symptom**: Script or CLI returns "UsernameExistsException".

**Solution**:
```bash
# Check current user status
aws cognito-idp admin-get-user \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username admin@lassare.com

# If user needs role assignment
aws cognito-idp admin-add-user-to-group \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME> \
  --group-name superadmin
```

### Issue: User Locked Out (MFA Lost)

**Solution**:
```bash
# Disable MFA for user (allows reset)
aws cognito-idp admin-set-user-mfa-preference \
  --user-pool-id us-east-1_XXXXXXXXX \
  --username <USERNAME> \
  --software-token-mfa-settings Enabled=false

# User can now log in with password and set up new MFA
```

## Configuration

### Environment Variables

Admin authentication uses these environment variables (configured in Lambda):

```bash
ADMIN_USER_POOL_ID=us-east-1_XXXXXXXXX  # Admin Cognito pool
ADMIN_REGION=us-east-1                   # AWS region
```

### Cognito Pool IDs

**IMPORTANT**: There are TWO separate Cognito pools:

1. **Customer Pool** (`us-east-1_XXXXXXXXX`): For customer users (portal.lassare.com)
2. **Admin Pool** (`us-east-1_XXXXXXXXX`): For Lassare staff (admin.lassare.com)

**Never** create admin users in the customer pool or vice versa!

## Best Practices

1. **Always use the automated script** for creating admin users
2. **Assign roles immediately** after manual user creation
3. **Follow principle of least privilege**: Assign minimum required role
4. **Audit role assignments regularly**: Review who has superadmin access
5. **Document role changes**: Note reason in audit log
6. **Rotate superadmin access**: Limit number of permanent superadmins
7. **Use temporary elevation**: Promote to superadmin when needed, demote after

## Future Enhancements

See `tasks.md` for planned improvements:
- **T-TBD**: Terraform automation for admin user creation
- **T-TBD**: Lambda trigger to auto-assign default role
- **T-TBD**: Admin user self-service portal for role requests
- **T-TBD**: Time-based role assignments (temporary superadmin access)
