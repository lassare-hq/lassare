#!/usr/bin/env python3
"""
VAPID Key Setup Script

Generates VAPID key pair for Web Push notifications and stores
the private key in AWS Secrets Manager.

Usage:
    python scripts/setup-vapid-keys.py --env dev
    python scripts/setup-vapid-keys.py --env prod

After running:
1. Add NEXT_PUBLIC_VAPID_PUBLIC_KEY to Amplify environment variables
2. Redeploy frontend to pick up the new key
"""

import argparse
import json
import sys

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:
    print("Error: boto3 is required. Install with: pip install boto3")
    sys.exit(1)

try:
    from py_vapid import Vapid
except ImportError:
    print("Error: py_vapid is required. Install with: pip install py-vapid")
    sys.exit(1)


def generate_vapid_keys():
    """Generate new VAPID key pair."""
    vapid = Vapid()
    vapid.generate_keys()

    # Get keys in the format needed
    private_key = vapid.private_key.private_bytes(
        encoding=__import__("cryptography.hazmat.primitives.serialization", fromlist=["Encoding"]).Encoding.PEM,
        format=__import__("cryptography.hazmat.primitives.serialization", fromlist=["PrivateFormat"]).PrivateFormat.PKCS8,
        encryption_algorithm=__import__("cryptography.hazmat.primitives.serialization", fromlist=["NoEncryption"]).NoEncryption(),
    ).decode("utf-8")

    # Get URL-safe base64 encoded public key for frontend
    public_key = vapid.public_key_urlsafe_base64()

    return private_key, public_key


def store_private_key(env: str, private_key: str, region: str = "us-east-1") -> bool:
    """Store private key in AWS Secrets Manager."""
    secret_name = f"lassare/{env}/vapid-private-key"

    client = boto3.client("secretsmanager", region_name=region)

    secret_value = json.dumps({
        "private_key": private_key,
        "description": "VAPID private key for Web Push notifications",
    })

    try:
        # Try to create new secret
        client.create_secret(
            Name=secret_name,
            Description="VAPID private key for Web Push notifications",
            SecretString=secret_value,
            Tags=[
                {"Key": "Environment", "Value": env},
                {"Key": "Service", "Value": "lassare-portal"},
                {"Key": "Component", "Value": "web-push"},
            ],
        )
        print(f"Created secret: {secret_name}")
        return True

    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceExistsException":
            # Secret exists, update it
            confirm = input(f"Secret {secret_name} already exists. Overwrite? (y/N): ")
            if confirm.lower() != "y":
                print("Aborted.")
                return False

            client.update_secret(
                SecretId=secret_name,
                SecretString=secret_value,
            )
            print(f"Updated secret: {secret_name}")
            return True
        else:
            print(f"Error storing secret: {e}")
            return False


def main():
    parser = argparse.ArgumentParser(
        description="Generate and store VAPID keys for Web Push notifications"
    )
    parser.add_argument(
        "--env",
        required=True,
        choices=["dev", "staging", "prod"],
        help="Environment (dev, staging, prod)",
    )
    parser.add_argument(
        "--region",
        default="us-east-1",
        help="AWS region (default: us-east-1)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate keys but don't store them",
    )

    args = parser.parse_args()

    print(f"Generating VAPID keys for {args.env} environment...")
    print()

    private_key, public_key = generate_vapid_keys()

    print("=" * 60)
    print("VAPID PUBLIC KEY (add to Amplify environment variables):")
    print("=" * 60)
    print()
    print(f"NEXT_PUBLIC_VAPID_PUBLIC_KEY={public_key}")
    print()

    if args.dry_run:
        print("Dry run - keys not stored.")
        print()
        print("Private key (for reference only, do not commit):")
        print(private_key[:50] + "...")
        return

    print("Storing private key in AWS Secrets Manager...")
    if store_private_key(args.env, private_key, args.region):
        print()
        print("=" * 60)
        print("SETUP COMPLETE!")
        print("=" * 60)
        print()
        print("Next steps:")
        print(f"1. Add to Amplify environment variables:")
        print(f"   NEXT_PUBLIC_VAPID_PUBLIC_KEY={public_key}")
        print()
        print("2. Redeploy the frontend to pick up the new key")
        print()
        print(f"3. The backend will automatically use the private key from:")
        print(f"   Secrets Manager: lassare/{args.env}/vapid-private-key")
    else:
        print("Failed to store private key.")
        sys.exit(1)


if __name__ == "__main__":
    main()
