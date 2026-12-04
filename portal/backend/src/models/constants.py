"""
DynamoDB Schema Constants

Centralized constants for DynamoDB partition key (PK) and sort key (SK) patterns.

Purpose: Prevent schema inconsistencies, typos, and case mismatches across repositories and Lambdas.

Usage:
    from portal.backend.src.models.constants import (
        COMPANY_PK_PREFIX,
        USER_SK_PREFIX,
        make_company_pk,
        make_user_sk,
    )

    # Create keys
    pk = make_company_pk(company_id)  # "COMPANY#{company_id}"
    sk = make_user_sk(user_id)        # "USER#{user_id}"

"""

# ============================================================================
# Partition Key (PK) Prefixes
# ============================================================================

COMPANY_PK_PREFIX = "COMPANY#"
USER_PK_PREFIX = "USER#"
APIKEY_PK_PREFIX = "APIKEY#"
INVITATION_PK_PREFIX = "INVITATION#"
ADMIN_AUDIT_PK = "ADMIN#AUDIT"
APPROVER_PK_PREFIX = "APPROVER#"

# ============================================================================
# Sort Key (SK) Prefixes
# ============================================================================

METADATA_SK = "METADATA"
USER_SK_PREFIX = "USER#"
ENV_SK_PREFIX = "ENV#"
PROJECT_SK_PREFIX = "PROJECT#"
WEBHOOK_SK_PREFIX = "WEBHOOK#"
USAGE_SK_PREFIX = "USAGE#"
INVITATION_SK_PREFIX = "INVITATION#"
APIKEY_SK_PREFIX = "APIKEY#"
ACTION_SK_PREFIX = "ACTION#"
APPROVER_SK_PREFIX = "APPROVER#"
POLICY_SK_PREFIX = "POLICY#"
VERIFIED_EMAIL_SK_PREFIX = "VERIFIED_EMAIL#"
EMAIL_DOMAIN_SK_PREFIX = "EMAIL_DOMAIN#"

# ============================================================================
# GSI Names
# ============================================================================

GSI1_NAME = "GSI1"  # UserLookup: PK=USER#{cognito_user_id}, SK=METADATA
GSI2_NAME = "GSI2"  # APIKeyLookup: PK=APIKEY#{hashed_key}, SK=METADATA
GSI3_NAME = "GSI3"  # InvitationLookup: PK=INVITATION#{token}, SK=METADATA
GSI4_NAME = "GSI4"  # ApproverStatusLookup: PK=APPROVER#STATUS#{status}, SK=COMPANY#{company_id}#{approver_id}

# ============================================================================
# GSI Key Attribute Names
# ============================================================================

GSI1_PK = "GSI1PK"
GSI1_SK = "GSI1SK"
GSI2_PK = "GSI2PK"
GSI2_SK = "GSI2SK"
GSI3_PK = "GSI3PK"
GSI3_SK = "GSI3SK"
GSI4_PK = "GSI4PK"
GSI4_SK = "GSI4SK"

# ============================================================================
# Entity Type Values (for filtering)
# ============================================================================

ENTITY_TYPE_COMPANY = "company"
ENTITY_TYPE_USER = "user"
ENTITY_TYPE_ENVIRONMENT = "environment"
ENTITY_TYPE_PROJECT = "project"
ENTITY_TYPE_WEBHOOK = "webhook"
ENTITY_TYPE_APIKEY = "apikey"
ENTITY_TYPE_INVITATION = "team_invitation"
ENTITY_TYPE_USAGE_METRICS = "usage_metrics"
ENTITY_TYPE_ADMIN_ACTION = "admin_action"
ENTITY_TYPE_APPROVER = "approver"
ENTITY_TYPE_POLICY = "policy"
ENTITY_TYPE_VERIFIED_EMAIL = "verified_email"
ENTITY_TYPE_EMAIL_DOMAIN = "email_domain"

# ============================================================================
# Helper Functions for Key Construction
# ============================================================================


def make_company_pk(company_id: str) -> str:
    """Construct company partition key: COMPANY#{company_id}"""
    return f"{COMPANY_PK_PREFIX}{company_id}"


def make_user_pk(user_id: str) -> str:
    """Construct user partition key for GSI1: USER#{user_id}"""
    return f"{USER_PK_PREFIX}{user_id}"


def make_apikey_pk(hashed_key: str) -> str:
    """Construct API key partition key for GSI2: APIKEY#{hashed_key}"""
    return f"{APIKEY_PK_PREFIX}{hashed_key}"


def make_invitation_pk(token: str) -> str:
    """Construct invitation partition key for GSI3: INVITATION#{token}"""
    return f"{INVITATION_PK_PREFIX}{token}"


def make_user_sk(user_id: str) -> str:
    """Construct user sort key: USER#{user_id}"""
    return f"{USER_SK_PREFIX}{user_id}"


def make_env_sk(environment_id: str) -> str:
    """Construct environment sort key: ENV#{environment_id}"""
    return f"{ENV_SK_PREFIX}{environment_id}"


def make_project_sk(environment_id: str, project_id: str) -> str:
    """Construct project sort key: ENV#{environment_id}#PROJECT#{project_id}"""
    return f"{ENV_SK_PREFIX}{environment_id}#{PROJECT_SK_PREFIX}{project_id}"


def make_webhook_sk(project_id: str, webhook_id: str) -> str:
    """Construct webhook sort key: PROJECT#{project_id}#WEBHOOK#{webhook_id}"""
    return f"{PROJECT_SK_PREFIX}{project_id}#{WEBHOOK_SK_PREFIX}{webhook_id}"


def make_usage_sk(period: str) -> str:
    """Construct usage metrics sort key: USAGE#{period} (e.g., USAGE#2025-01-09)"""
    return f"{USAGE_SK_PREFIX}{period}"


def make_invitation_sk(email: str) -> str:
    """Construct team invitation sort key: INVITATION#{email}"""
    return f"{INVITATION_SK_PREFIX}{email}"


def make_apikey_sk(key_id: str) -> str:
    """Construct API key sort key: APIKEY#{key_id}"""
    return f"{APIKEY_SK_PREFIX}{key_id}"


def make_admin_action_sk(timestamp: str, company_id: str) -> str:
    """Construct admin action sort key: ACTION#{timestamp}#{company_id}"""
    return f"{ACTION_SK_PREFIX}{timestamp}#{company_id}"


# ============================================================================
# Key Pattern Validators
# ============================================================================


def is_valid_company_pk(pk: str) -> bool:
    """Validate partition key starts with COMPANY# prefix"""
    return pk.startswith(COMPANY_PK_PREFIX)


def is_valid_user_sk(sk: str) -> bool:
    """Validate sort key starts with USER# prefix"""
    return sk.startswith(USER_SK_PREFIX)


def is_valid_project_sk(sk: str) -> bool:
    """Validate sort key contains PROJECT# pattern"""
    return PROJECT_SK_PREFIX in sk


def is_valid_webhook_sk(sk: str) -> bool:
    """Validate sort key contains WEBHOOK# pattern"""
    return WEBHOOK_SK_PREFIX in sk


# ============================================================================
# Key Extractors
# ============================================================================


def extract_company_id(pk: str) -> str:
    """Extract company ID from partition key: COMPANY#{company_id} → company_id"""
    if not pk.startswith(COMPANY_PK_PREFIX):
        raise ValueError(f"Invalid company PK format: {pk}")
    return pk[len(COMPANY_PK_PREFIX):]


def extract_user_id(sk: str) -> str:
    """Extract user ID from sort key: USER#{user_id} → user_id"""
    if not sk.startswith(USER_SK_PREFIX):
        raise ValueError(f"Invalid user SK format: {sk}")
    return sk[len(USER_SK_PREFIX):]


def extract_environment_id(sk: str) -> str:
    """Extract environment ID from sort key: ENV#{environment_id}#... → environment_id"""
    if not sk.startswith(ENV_SK_PREFIX):
        raise ValueError(f"Invalid environment SK format: {sk}")

    # Handle both "ENV#{env_id}" and "ENV#{env_id}#PROJECT#{proj_id}"
    parts = sk[len(ENV_SK_PREFIX):].split("#")
    return parts[0]


def extract_project_id(sk: str) -> str:
    """Extract project ID from sort key: ...#PROJECT#{project_id} → project_id"""
    if PROJECT_SK_PREFIX not in sk:
        raise ValueError(f"Invalid project SK format: {sk}")

    parts = sk.split(PROJECT_SK_PREFIX)
    if len(parts) < 2:
        raise ValueError(f"Invalid project SK format: {sk}")

    # Handle both "ENV#...#PROJECT#{proj_id}" and "PROJECT#{proj_id}#WEBHOOK#{...}"
    project_part = parts[1]
    webhook_split = project_part.split(f"#{WEBHOOK_SK_PREFIX}")
    return webhook_split[0]


def extract_webhook_id(sk: str) -> str:
    """Extract webhook ID from sort key: ...#WEBHOOK#{webhook_id} → webhook_id"""
    if WEBHOOK_SK_PREFIX not in sk:
        raise ValueError(f"Invalid webhook SK format: {sk}")

    parts = sk.split(WEBHOOK_SK_PREFIX)
    if len(parts) < 2:
        raise ValueError(f"Invalid webhook SK format: {sk}")

    return parts[1]


def make_approver_sk(approver_id: str) -> str:
    """Construct approver sort key: APPROVER#{approver_id}"""
    return f"{APPROVER_SK_PREFIX}{approver_id}"


def make_approver_status_gsi_pk(status: str) -> str:
    """Construct GSI4 PK for approver status lookup: APPROVER#STATUS#{status}"""
    return f"{APPROVER_PK_PREFIX}STATUS#{status}"


def make_approver_status_gsi_sk(company_id: str, approver_id: str) -> str:
    """Construct GSI4 SK: COMPANY#{company_id}#{approver_id}"""
    return f"{COMPANY_PK_PREFIX}{company_id}#{approver_id}"


def extract_approver_id(sk: str) -> str:
    """Extract approver ID from sort key: APPROVER#{approver_id} → approver_id"""
    if not sk.startswith(APPROVER_SK_PREFIX):
        raise ValueError(f"Invalid approver SK format: {sk}")
    return sk[len(APPROVER_SK_PREFIX):]


def make_project_pk(project_id: str) -> str:
    """Construct project partition key: PROJECT#{project_id}"""
    return f"{PROJECT_SK_PREFIX}{project_id}"


def make_policy_sk(policy_id: str) -> str:
    """Construct policy sort key: POLICY#{policy_id}"""
    return f"{POLICY_SK_PREFIX}{policy_id}"


def extract_policy_id(sk: str) -> str:
    """Extract policy ID from sort key: POLICY#{policy_id} → policy_id"""
    if not sk.startswith(POLICY_SK_PREFIX):
        raise ValueError(f"Invalid policy SK format: {sk}")
    return sk[len(POLICY_SK_PREFIX):]


def make_verified_email_sk(email_hash: str) -> str:
    """Construct verified email sort key: VERIFIED_EMAIL#{email_hash}"""
    return f"{VERIFIED_EMAIL_SK_PREFIX}{email_hash}"


def extract_email_hash(sk: str) -> str:
    """Extract email hash from sort key: VERIFIED_EMAIL#{email_hash} → email_hash"""
    if not sk.startswith(VERIFIED_EMAIL_SK_PREFIX):
        raise ValueError(f"Invalid verified email SK format: {sk}")
    return sk[len(VERIFIED_EMAIL_SK_PREFIX):]


def make_email_domain_sk(domain: str) -> str:
    """Construct email domain sort key: EMAIL_DOMAIN#{domain}"""
    return f"{EMAIL_DOMAIN_SK_PREFIX}{domain.lower()}"


def extract_domain_from_sk(sk: str) -> str:
    """Extract domain from sort key: EMAIL_DOMAIN#{domain} → domain"""
    if not sk.startswith(EMAIL_DOMAIN_SK_PREFIX):
        raise ValueError(f"Invalid email domain SK format: {sk}")
    return sk[len(EMAIL_DOMAIN_SK_PREFIX):]
