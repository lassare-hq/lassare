"""
User Repository

DynamoDB operations for User entity.

Schema:
- PK: COMPANY#{company_id}
- SK: USER#{user_id}
- GSI1PK: USER#{cognito_user_id} (for Cognito → User lookup)
- GSI1SK: METADATA
- Table: lassare-portal-{env}

Operations:
- Create user (during invitation acceptance)
- Get user by Portal user_id
- Get user by Cognito user_id (GSI1 query)
- List users in company
- Update user profile
- Update role and permissions (admin only)
- Delete user (admin only)
"""

import logging
from datetime import UTC, datetime

import boto3
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.user import User, UserRole
from portal.backend.src.utils.exceptions import NotFoundError, RepositoryError

logger = logging.getLogger(__name__)
settings = get_portal_settings()


class UserRepository:
    """
    Repository for User entities.

    Provides user management operations including:
    - CRUD operations
    - Cognito user_id → Portal user lookup (GSI1)
    - Company-scoped user queries
    - Role and permission updates
    """

    def __init__(self):
        """Initialize user repository."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)

    def _get_pk(self, company_id: str) -> str:
        """Generate partition key for user (company-scoped)."""
        return f"COMPANY#{company_id}"

    def _get_sk(self, user_id: str) -> str:
        """Generate sort key for user."""
        return f"USER#{user_id}"

    def _parse_item(self, item: dict) -> User:
        """
        Convert DynamoDB item to User model.

        Handles:
        - Both snake_case and camelCase field names (User model has populate_by_name=True)
        - DynamoDB LIST format for environment_access
        - Missing cognito_user_id (extracts from GSI1PK)

        Args:
            item: DynamoDB item dictionary

        Returns:
            User instance
        """
        # Extract user_id and company_id from PK/SK before removing them
        # PK format: "COMPANY#{company_id}", SK format: "USER#{user_id}"
        user_data = {k: v for k, v in item.items() if k not in ["PK", "SK", "entity_type"]}

        # Extract company_id from PK if not present
        if "company_id" not in user_data and "companyId" not in user_data:
            if "PK" in item and isinstance(item["PK"], str):
                user_data["company_id"] = item["PK"].replace("COMPANY#", "")

        # Extract user_id from SK if not present
        if "user_id" not in user_data and "userId" not in user_data:
            if "SK" in item and isinstance(item["SK"], str):
                user_data["user_id"] = item["SK"].replace("USER#", "")

        # Extract cognito_user_id from GSI1PK if not present in item
        # GSI1PK format: "USER#{cognito_user_id}"
        if "cognito_user_id" not in user_data and "cognitoUserId" not in user_data:
            if "GSI1PK" in user_data and isinstance(user_data["GSI1PK"], str):
                user_data["cognito_user_id"] = user_data["GSI1PK"].replace("USER#", "")

        # Remove GSI keys after extracting cognito_user_id
        user_data.pop("GSI1PK", None)
        user_data.pop("GSI1SK", None)

        # Parse environment_access if it's DynamoDB LIST format
        if "environment_access" in user_data and isinstance(user_data["environment_access"], list):
            # DynamoDB LIST format: [{"S": "staging"}, {"S": "production"}]
            if user_data["environment_access"] and isinstance(user_data["environment_access"][0], dict):
                user_data["environment_access"] = [env.get("S", env) for env in user_data["environment_access"]]

        # Also handle camelCase variant
        if "environmentAccess" in user_data and isinstance(user_data["environmentAccess"], list):
            if user_data["environmentAccess"] and isinstance(user_data["environmentAccess"][0], dict):
                user_data["environmentAccess"] = [env.get("S", env) for env in user_data["environmentAccess"]]

        # Handle null values that should use defaults (DynamoDB null != missing field)
        # These fields have defaults but null is not a valid value
        if user_data.get("environmentAccess") is None:
            user_data.pop("environmentAccess", None)
        if user_data.get("environment_access") is None:
            user_data.pop("environment_access", None)
        if user_data.get("active") is None:
            user_data.pop("active", None)

        # Convert to User model (handles both snake_case and camelCase due to populate_by_name=True)
        return User.model_validate(user_data)

    def create(self, user: User) -> User:
        """
        Create new user.

        Called when user accepts invitation or during Cognito post-confirmation.

        Args:
            user: User instance to create

        Returns:
            Created user

        Raises:
            RepositoryError: If user creation fails
        """
        pk = self._get_pk(user.company_id)
        sk = self._get_sk(user.user_id)

        # Add DynamoDB-specific fields
        item = user.model_dump(by_alias=True)
        item["PK"] = pk
        item["SK"] = sk
        item["entity_type"] = "user"  # Required for pre-token Lambda filtering

        # Add GSI1 keys for Cognito user_id → User lookup
        item["GSI1PK"] = f"USER#{user.cognito_user_id}"
        item["GSI1SK"] = "METADATA"

        try:
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK)",  # Prevent duplicates
            )

            logger.info(
                f"Created user: {user.user_id}",
                extra={
                    "user_id": user.user_id,
                    "company_id": user.company_id,
                    "email": user.email,
                    "role": user.role.value,
                },
            )

            return user

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise RepositoryError(f"User already exists: {user.user_id}")
        except Exception as e:
            logger.error(f"Failed to create user: {e}", exc_info=True)
            raise RepositoryError(f"Failed to create user: {e}") from e

    def get(self, company_id: str, user_id: str) -> User | None:
        """
        Get user by Portal user_id.

        Args:
            company_id: Company ID (for multi-tenancy)
            user_id: Portal user ID

        Returns:
            User instance or None if not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            response = self.table.get_item(Key={"PK": pk, "SK": sk})

            if "Item" not in response:
                return None

            return self._parse_item(response["Item"])

        except Exception as e:
            logger.error(f"Failed to get user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to get user: {e}") from e

    def get_by_cognito_user_id(self, cognito_user_id: str) -> User | None:
        """
        Get user by Cognito user_id (from JWT sub claim).

        Uses GSI1 for fast lookup: GSI1PK = USER#{cognito_user_id}
        Falls back to table scan if GSI1 not populated (for legacy users).

        Args:
            cognito_user_id: AWS Cognito user_id (sub claim)

        Returns:
            User instance or None if not found

        Raises:
            RepositoryError: If query fails
        """
        try:
            # Try GSI1 lookup first (fast path)
            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression="GSI1PK = :gsi1pk AND GSI1SK = :gsi1sk",
                ExpressionAttributeValues={":gsi1pk": f"USER#{cognito_user_id}", ":gsi1sk": "METADATA"},
                Limit=1,  # Should only be one user per Cognito ID
            )

            items = response.get("Items", [])
            if items:
                return self._parse_item(items[0])

            # Fallback: scan for legacy users without GSI1 keys
            # This handles users created before GSI1PK was set
            logger.info(f"GSI1 lookup failed for {cognito_user_id}, trying scan fallback")
            from boto3.dynamodb.conditions import Attr

            # Note: Limit is applied BEFORE filter in DynamoDB scans, so we
            # must scan without limit and take first match from results
            scan_response = self.table.scan(
                FilterExpression=(
                    (Attr("cognito_user_id").eq(cognito_user_id) | Attr("cognitoUserId").eq(cognito_user_id))
                    & Attr("entity_type").eq("user")
                ),
            )

            scan_items = scan_response.get("Items", [])
            if scan_items:
                # Found user - also update GSI1 keys for future fast lookups
                item = scan_items[0]
                try:
                    self.table.update_item(
                        Key={"PK": item["PK"], "SK": item["SK"]},
                        UpdateExpression="SET GSI1PK = :gsi1pk, GSI1SK = :gsi1sk",
                        ExpressionAttributeValues={
                            ":gsi1pk": f"USER#{cognito_user_id}",
                            ":gsi1sk": "METADATA",
                        },
                    )
                    logger.info(f"Backfilled GSI1 keys for user {item.get('user_id', item.get('userId'))}")
                except Exception as e:
                    logger.warning(f"Failed to backfill GSI1 keys: {e}")

                return self._parse_item(item)

            return None

        except Exception as e:
            logger.error(f"Failed to get user by Cognito ID {cognito_user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to query user by Cognito ID: {e}") from e

    def get_by_email(self, email: str, company_id: str | None = None) -> User | None:
        """
        Get user by email address.

        If company_id is provided, searches only within that company (efficient).
        If company_id is None, performs a global scan (less efficient, use sparingly).

        Args:
            email: User email address
            company_id: Optional company ID for scoped search

        Returns:
            User instance or None if not found
        """
        if company_id:
            # Efficient: Query all users in company and filter by email
            users = self.list_by_company(company_id)
            for user in users:
                if user.email.lower() == email.lower():
                    return user
            return None
        else:
            # Global scan: Needed for password reset and email verification
            # where we don't have company_id context
            try:
                response = self.table.scan(
                    FilterExpression="entity_type = :et AND email = :email",
                    ExpressionAttributeValues={
                        ":et": "user",
                        ":email": email.lower(),
                    },
                )
                items = response.get("Items", [])
                if items:
                    return self._parse_item(items[0])
                return None
            except Exception as e:
                logger.warning(f"Failed to find user by email {email}: {e}")
                return None

    def list_by_company(self, company_id: str) -> list[User]:
        """
        List all users in a company.

        Args:
            company_id: Company ID

        Returns:
            List of User instances (may be empty)

        Raises:
            RepositoryError: If query fails
        """
        pk = self._get_pk(company_id)

        try:
            response = self.table.query(
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
                ExpressionAttributeValues={":pk": pk, ":sk_prefix": "USER#"},
            )

            items = response.get("Items", [])
            return [self._parse_item(item) for item in items]

        except Exception as e:
            logger.error(f"Failed to list users for company {company_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to list users: {e}") from e

    def update_profile(
        self,
        company_id: str,
        user_id: str,
        full_name: str | None = None,
        avatar_url: str | None = None,
        preferences: dict | None = None,
    ) -> User:
        """
        Update user profile information.

        Args:
            company_id: Company ID
            user_id: User ID
            full_name: Updated full name (optional)
            avatar_url: Updated avatar URL (optional)
            preferences: Updated preferences dict (optional)

        Returns:
            Updated user

        Raises:
            NotFoundError: If user not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        # Build update expression
        update_parts = []
        expression_values = {":now": datetime.now(UTC).isoformat()}
        expression_names = {"#updatedAt": "updatedAt"}

        if full_name is not None:
            update_parts.append("#fullName = :fullName")
            expression_names["#fullName"] = "fullName"
            expression_values[":fullName"] = full_name

        if avatar_url is not None:
            update_parts.append("#avatarUrl = :avatarUrl")
            expression_names["#avatarUrl"] = "avatarUrl"
            expression_values[":avatarUrl"] = avatar_url

        if preferences is not None:
            update_parts.append("#preferences = :preferences")
            expression_names["#preferences"] = "preferences"
            expression_values[":preferences"] = preferences

        update_parts.append("#updatedAt = :now")

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET " + ", ".join(update_parts),
                ExpressionAttributeNames=expression_names,
                ExpressionAttributeValues=expression_values,
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update profile for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update profile: {e}") from e

    def update_terms_acceptance(
        self,
        company_id: str,
        user_id: str,
        terms_version: str,
        privacy_version: str,
        dpa_version: str,
        accepted_at: str,
    ) -> User:
        """
        Update user's terms, privacy policy, and DPA acceptance.

        Args:
            company_id: Company ID
            user_id: User ID
            terms_version: Terms of Service version accepted
            privacy_version: Privacy Policy version accepted
            dpa_version: Data Processing Agreement version accepted
            accepted_at: ISO 8601 timestamp of acceptance

        Returns:
            Updated user

        Raises:
            NotFoundError: If user not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression=(
                    "SET termsVersion = :terms_version, "
                    "termsAcceptedAt = :terms_accepted, "
                    "privacyVersion = :privacy_version, "
                    "privacyAcceptedAt = :privacy_accepted, "
                    "dpaVersion = :dpa_version, "
                    "dpaAcceptedAt = :dpa_accepted, "
                    "updatedAt = :now"
                ),
                ExpressionAttributeValues={
                    ":terms_version": terms_version,
                    ":terms_accepted": accepted_at,
                    ":privacy_version": privacy_version,
                    ":privacy_accepted": accepted_at,
                    ":dpa_version": dpa_version,
                    ":dpa_accepted": accepted_at,
                    ":now": accepted_at,
                },
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update terms acceptance for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update terms acceptance: {e}") from e

    def update_role_and_permissions(
        self, company_id: str, user_id: str, role: UserRole | None = None, environment_access: list[str] | None = None
    ) -> User:
        """
        Update user role and environment access (admin operation).

        Args:
            company_id: Company ID
            user_id: User ID
            role: New role (optional)
            environment_access: New environment access list (optional)

        Returns:
            Updated user

        Raises:
            NotFoundError: If user not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        # Build update expression
        update_parts = []
        expression_values = {":now": datetime.now(UTC).isoformat()}
        expression_names = {"#updatedAt": "updatedAt"}

        if role is not None:
            update_parts.append("#role = :role")
            expression_names["#role"] = "role"
            expression_values[":role"] = role.value

        if environment_access is not None:
            update_parts.append("#envAccess = :envAccess")
            expression_names["#envAccess"] = "environmentAccess"
            expression_values[":envAccess"] = environment_access

        update_parts.append("#updatedAt = :now")

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET " + ", ".join(update_parts),
                ExpressionAttributeNames=expression_names,
                ExpressionAttributeValues=expression_values,
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Updated role/permissions for user {user_id}", extra={"user_id": user_id, "company_id": company_id}
            )
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update permissions for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update permissions: {e}") from e

    def update_last_login(self, company_id: str, user_id: str) -> User:
        """
        Update user's last login timestamp.

        Args:
            company_id: Company ID
            user_id: User ID

        Returns:
            Updated user
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET #lastLogin = :now",
                ExpressionAttributeNames={"#lastLogin": "lastLoginAt"},
                ExpressionAttributeValues={":now": datetime.now(UTC).isoformat()},
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            return self._parse_item(updated_item)

        except Exception as e:
            logger.warning(f"Failed to update last login for user {user_id}: {e}")
            # Non-critical, don't raise exception
            return None

    def update_personal_api_key(
        self, company_id: str, user_id: str, api_key_id: str | None
    ) -> User:
        """
        Update user's personal API key ID.

        Args:
            company_id: Company ID
            user_id: User ID
            api_key_id: Personal API key ID, or None to clear

        Returns:
            Updated user
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            if api_key_id is None:
                # Remove the attribute
                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="REMOVE personalApiKeyId",
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )
            else:
                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="SET personalApiKeyId = :keyId",
                    ExpressionAttributeValues={":keyId": api_key_id},
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Updated personal API key for user {user_id}",
                extra={"user_id": user_id, "has_key": api_key_id is not None},
            )
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update personal API key for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update personal API key: {e}") from e

    def update_slack_user_id(
        self,
        company_id: str,
        user_id: str,
        slack_user_id: str | None,
        slack_display_name: str | None = None,
    ) -> User:
        """
        Update user's Slack user ID and display name for MCP ask tool DMs.

        Args:
            company_id: Company ID
            user_id: User ID
            slack_user_id: Slack user ID (U...), or None to clear
            slack_display_name: Slack display name (optional)

        Returns:
            Updated user
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            if slack_user_id is None:
                # Remove Slack attributes (also removes legacy slackAccessToken)
                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="REMOVE slackUserId, slackDisplayName, slackAccessToken",
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )
            else:
                # Build update expression dynamically
                update_expr = "SET slackUserId = :slackId"
                expr_values: dict = {":slackId": slack_user_id}

                if slack_display_name:
                    update_expr += ", slackDisplayName = :displayName"
                    expr_values[":displayName"] = slack_display_name

                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression=update_expr,
                    ExpressionAttributeValues=expr_values,
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Updated Slack user ID for user {user_id}",
                extra={"user_id": user_id, "has_slack": slack_user_id is not None},
            )
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update Slack user ID for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update Slack user ID: {e}") from e

    def update_slack_access_token(
        self,
        company_id: str,
        user_id: str,
        slack_access_token: str | None,
        slack_user_id: str | None = None,
        slack_display_name: str | None = None,
    ) -> User:
        """
        DEPRECATED: Use update_slack_user_id() instead.

        This method was used for User OAuth tokens. The ask tool now uses
        Bot OAuth via the company's workspace token.

        Kept for backward compatibility with OAuth callback endpoint.

        Args:
            company_id: Company ID
            user_id: User ID
            slack_access_token: Encrypted Slack User OAuth token, or None to clear
            slack_user_id: Slack user ID (U...) from OAuth response
            slack_display_name: Slack display name (optional)

        Returns:
            Updated user
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            if slack_access_token is None:
                # Remove all Slack-related attributes
                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression="REMOVE slackAccessToken, slackUserId, slackDisplayName",
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )
            else:
                # Build update expression dynamically
                update_expr = "SET slackAccessToken = :token"
                expr_values: dict = {":token": slack_access_token}

                if slack_user_id:
                    update_expr += ", slackUserId = :slackId"
                    expr_values[":slackId"] = slack_user_id

                if slack_display_name:
                    update_expr += ", slackDisplayName = :displayName"
                    expr_values[":displayName"] = slack_display_name

                response = self.table.update_item(
                    Key={"PK": pk, "SK": sk},
                    UpdateExpression=update_expr,
                    ExpressionAttributeValues=expr_values,
                    ConditionExpression="attribute_exists(PK)",
                    ReturnValues="ALL_NEW",
                )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Updated Slack access token for user {user_id}",
                extra={"user_id": user_id, "has_token": slack_access_token is not None},
            )
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update Slack access token for user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update Slack access token: {e}") from e

    def deactivate(self, company_id: str, user_id: str) -> User:
        """
        Deactivate user account (soft delete).

        Args:
            company_id: Company ID
            user_id: User ID

        Returns:
            Updated user with active=False
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET #active = :false, #updatedAt = :now",
                ExpressionAttributeNames={"#active": "active", "#updatedAt": "updatedAt"},
                ExpressionAttributeValues={":false": False, ":now": datetime.now(UTC).isoformat()},
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(f"Deactivated user: {user_id}")
            return self._parse_item(updated_item)

        except Exception as e:
            logger.error(f"Failed to deactivate user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to deactivate user: {e}") from e

    def delete(self, company_id: str, user_id: str) -> bool:
        """
        Soft delete user (sets active=False, preserves audit history).

        Keeps user record for:
        - Audit trail and compliance
        - Login history preservation
        - Ability to reactivate user
        - Historical action attribution

        Args:
            company_id: Company ID
            user_id: User ID

        Returns:
            True if deleted, False if not found
        """
        from datetime import UTC, datetime

        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        try:
            # Soft delete: set active=False, record deletion timestamp
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET active = :false, deleted_at = :now",
                ExpressionAttributeValues={
                    ":false": False,
                    ":now": datetime.now(UTC).isoformat(),
                },
                ConditionExpression="attribute_exists(PK)",  # Ensure user exists
                ReturnValues="ALL_NEW",
            )
            logger.info(f"Soft deleted user: {user_id} (active=False)")
            return True

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            # User doesn't exist
            logger.warning(f"Cannot delete user {user_id} - not found")
            return False

        except Exception as e:
            logger.error(f"Failed to delete user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to delete user: {e}") from e

    def update(self, company_id: str, user_id: str, fields: dict) -> User:
        """
        Update arbitrary user fields.

        Args:
            company_id: Company ID
            user_id: User ID
            fields: Dictionary of field names (camelCase) and values to update

        Returns:
            Updated user

        Raises:
            NotFoundError: If user not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk(user_id)

        # Build update expression
        update_parts = []
        expression_values = {":now": datetime.now(UTC).isoformat()}
        expression_names = {"#updatedAt": "updatedAt"}

        for idx, (field_name, value) in enumerate(fields.items()):
            attr_name = f"#attr{idx}"
            attr_value = f":val{idx}"
            update_parts.append(f"{attr_name} = {attr_value}")
            expression_names[attr_name] = field_name
            expression_values[attr_value] = value

        update_parts.append("#updatedAt = :now")

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET " + ", ".join(update_parts),
                ExpressionAttributeNames=expression_names,
                ExpressionAttributeValues=expression_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Updated user {user_id}",
                extra={"user_id": user_id, "fields": list(fields.keys())},
            )
            return self._parse_item(updated_item)

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"User not found: {user_id}")
        except Exception as e:
            logger.error(f"Failed to update user {user_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update user: {e}") from e


# Example usage:
"""
from portal.backend.src.repositories import UserRepository
from portal.backend.src.models import User, UserRole

repo = UserRepository()

# Create user (during Cognito post-confirmation)
user = User(
    user_id="usr_abc123",
    cognito_user_id="9a7b8c6d-1234-5678-9abc-def012345678",
    company_id="comp_xyz",
    email="john@example.com",
    full_name="John Doe",
    role=UserRole.DEVELOPER,
    environment_access=["staging"],
    created_at=datetime.now(UTC).isoformat()
)
repo.create(user)

# Get user by Cognito ID (during JWT authentication)
user = repo.get_by_cognito_user_id("9a7b8c6d-1234-5678-9abc-def012345678")

# List company users
users = repo.list_by_company("comp_xyz")

# Update role (admin operation)
repo.update_role_and_permissions(
    "comp_xyz",
    "usr_abc123",
    role=UserRole.ADMIN,
    environment_access=["staging", "production"]
)

# Deactivate user
repo.deactivate("comp_xyz", "usr_abc123")
"""
