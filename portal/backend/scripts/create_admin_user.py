#!/usr/bin/env python3
"""
Create Admin User with Role Assignment

Creates a new admin user in the Lassare admin Cognito pool and immediately
assigns them to a role group to prevent authentication issues.

Usage:
    python create_admin_user.py admin@lassare.com superadmin
    python create_admin_user.py admin@lassare.com --role operator
    python create_admin_user.py admin@lassare.com  # defaults to superadmin

Available Roles:
    - viewer: Read-only access (view companies, webhooks, audit logs)
    - operator: Standard admin (can suspend companies, adjust limits, retry webhooks)
    - superadmin: Full admin access (can create admin users, modify all settings)

Requirements:
    - AWS credentials configured (AWS_PROFILE or default credentials)
    - Permission to call cognito-idp:AdminCreateUser and AdminAddUserToGroup

Security:
    - User created with email verification
    - Temporary password sent via email
    - MFA enforced after first login
    - Role assigned atomically (prevents role-less admin users)
"""

import argparse
import os
import sys

import boto3
from botocore.exceptions import ClientError

# Configuration
ADMIN_POOL_ID = os.environ.get("ADMIN_USER_POOL_ID", "us-east-1_XXXXXXXXX")
ADMIN_REGION = os.environ.get("ADMIN_REGION", "us-east-1")
VALID_ROLES = ["viewer", "operator", "superadmin"]


def create_admin_with_role(
    email: str,
    role: str = "superadmin",
    pool_id: str = ADMIN_POOL_ID,
    region: str = ADMIN_REGION,
) -> str | None:
    """
    Create admin user and assign role in one operation.

    Args:
        email: Admin email address (must be @lassare.com or @stooj.co)
        role: Role to assign (viewer, operator, superadmin)
        pool_id: Cognito user pool ID
        region: AWS region

    Returns:
        Username (UUID) of created user, or None if failed

    Raises:
        ValueError: If email domain is invalid or role is invalid
        ClientError: If AWS API call fails
    """
    # Validate email domain
    if not email.endswith("@lassare.com") and not email.endswith("@stooj.co"):
        raise ValueError(
            f"Invalid email domain: {email}. Admin users must use @lassare.com or @stooj.co"
        )

    # Validate role
    if role not in VALID_ROLES:
        raise ValueError(
            f"Invalid role: {role}. Valid roles: {', '.join(VALID_ROLES)}"
        )

    cognito = boto3.client("cognito-idp", region_name=region)

    try:
        # Step 1: Create user
        print(f"Creating admin user: {email}")
        create_response = cognito.admin_create_user(
            UserPoolId=pool_id,
            Username=email,
            UserAttributes=[
                {"Name": "email", "Value": email},
                {"Name": "email_verified", "Value": "true"},
            ],
            DesiredDeliveryMediums=["EMAIL"],
        )

        username = create_response["User"]["Username"]
        print(f"✓ User created with username: {username}")

        # Step 2: Immediately assign role (critical to prevent auth issues!)
        print(f"Assigning role: {role}")
        cognito.admin_add_user_to_group(
            UserPoolId=pool_id, Username=username, GroupName=role
        )
        print(f"✓ Role assigned: {role}")

        # Step 3: Verify role assignment
        groups_response = cognito.admin_list_groups_for_user(
            UserPoolId=pool_id, Username=username
        )
        assigned_groups = [group["GroupName"] for group in groups_response["Groups"]]

        if role not in assigned_groups:
            print(f"⚠ Warning: Role {role} not found in user's groups: {assigned_groups}")
            return None

        print("\n✅ SUCCESS: Admin user created and configured")
        print(f"   Email: {email}")
        print(f"   Username: {username}")
        print(f"   Role: {role}")
        print(f"   Groups: {', '.join(assigned_groups)}")
        print(f"\n📧 Temporary password sent to {email}")
        print("   User will be prompted to change password and setup MFA on first login")

        return username

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        if error_code == "UsernameExistsException":
            print(f"❌ User already exists: {email}")
            print("   To assign role to existing user, use:")
            print(
                f"   aws cognito-idp admin-add-user-to-group --user-pool-id {pool_id} --username <USERNAME> --group-name {role}"
            )
        elif error_code == "InvalidParameterException":
            print(f"❌ Invalid parameter: {error_message}")
        elif error_code == "ResourceNotFoundException":
            print(f"❌ User pool not found: {pool_id}")
            print("   Check ADMIN_USER_POOL_ID environment variable")
        else:
            print(f"❌ Failed to create admin user: {error_code}")
            print(f"   Message: {error_message}")

        return None

    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return None


def list_admin_roles(pool_id: str = ADMIN_POOL_ID, region: str = ADMIN_REGION) -> None:
    """List all available admin roles with descriptions."""
    cognito = boto3.client("cognito-idp", region_name=region)

    try:
        response = cognito.list_groups(UserPoolId=pool_id)
        groups = response.get("Groups", [])

        print("Available Admin Roles:")
        print("=" * 60)
        for group in groups:
            name = group["GroupName"]
            description = group.get("Description", "No description")
            print(f"\n{name}:")
            print(f"  {description}")
        print()

    except ClientError as e:
        print(f"❌ Failed to list roles: {e}")


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Create Lassare admin user with role assignment",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Create superadmin
  python create_admin_user.py admin@lassare.com

  # Create operator
  python create_admin_user.py operator@lassare.com --role operator

  # Create viewer
  python create_admin_user.py viewer@example.com --role viewer

  # List available roles
  python create_admin_user.py --list-roles
        """,
    )

    parser.add_argument("email", nargs="?", help="Admin email address")
    parser.add_argument(
        "--role",
        "-r",
        default="superadmin",
        choices=VALID_ROLES,
        help="Role to assign (default: superadmin)",
    )
    parser.add_argument(
        "--list-roles",
        "-l",
        action="store_true",
        help="List available roles and exit",
    )
    parser.add_argument(
        "--pool-id",
        default=ADMIN_POOL_ID,
        help=f"Admin user pool ID (default: {ADMIN_POOL_ID})",
    )
    parser.add_argument(
        "--region", default=ADMIN_REGION, help=f"AWS region (default: {ADMIN_REGION})"
    )

    args = parser.parse_args()

    # List roles and exit
    if args.list_roles:
        list_admin_roles(args.pool_id, args.region)
        sys.exit(0)

    # Validate email provided
    if not args.email:
        parser.print_help()
        print("\n❌ Error: email address required")
        sys.exit(1)

    # Create admin user
    result = create_admin_with_role(
        email=args.email, role=args.role, pool_id=args.pool_id, region=args.region
    )

    sys.exit(0 if result else 1)


if __name__ == "__main__":
    main()
