#!/usr/bin/env python3
"""
Test script to demonstrate Lassare SDK blocking behavior.

This script shows how pause_for_human() BLOCKS execution until a human
approves, rejects, or the request expires. Run this to experience the
actual blocking behavior in your terminal.

Usage:
    # Set environment variables
    export LASSARE_API_KEY="lsk_your_api_key_here"
    export LASSARE_PROJECT_ID="proj_your_project_id"
    export LASSARE_POLICY_ID="pol_your_policy_id"  # optional
    export LASSARE_WS_URL="wss://ws-dev.lassare.com"  # optional, defaults to wss://ws.lassare.com

    # Run the script
    python test_blocking.py

What happens:
    1. Script creates an approval request
    2. Notifications are sent to your configured approvers
    3. Script BLOCKS here - waiting for approval
    4. Once approved/rejected/expired, script continues and prints the result

This is exactly what your AI agent will experience when calling pause_for_human().
"""

import os
import sys
import time

# Add parent directory to path for local development
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lassare import LassareClient, PauseRequest, RequestStatus, DecisionTimeoutError


def main():
    # Get configuration from environment
    api_key = os.environ.get("LASSARE_API_KEY")
    project_id = os.environ.get("LASSARE_PROJECT_ID")
    policy_id = os.environ.get("LASSARE_POLICY_ID")  # Optional
    ws_url = os.environ.get("LASSARE_WS_URL", "wss://ws.lassare.com")

    if not api_key:
        print("Error: LASSARE_API_KEY environment variable is required")
        print("Set it with: export LASSARE_API_KEY='lsk_your_key_here'")
        sys.exit(1)

    if not project_id:
        print("Error: LASSARE_PROJECT_ID environment variable is required")
        print("Set it with: export LASSARE_PROJECT_ID='proj_your_id_here'")
        sys.exit(1)

    print("=" * 60)
    print("Lassare SDK Blocking Test")
    print("=" * 60)
    print()
    print(f"WS URL:     {ws_url}")
    print(f"Project ID: {project_id}")
    print(f"Policy ID:  {policy_id or '(default)'}")
    print()

    # Initialize client
    client = LassareClient(
        api_key=api_key,
        ws_url=ws_url,
    )

    # Create request
    request = PauseRequest(
        project_id=project_id,
        policy_id=policy_id,
        title="Test Blocking Behavior",
        description="This is a test to verify the SDK blocking behavior works correctly.",
        payload={
            "test": True,
            "source": "test_blocking.py",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
    )

    print("Creating approval request...")
    print()
    print("-" * 60)
    print(">>> pause_for_human() called - BLOCKING until decision...")
    print("-" * 60)
    print()
    print("Go to your email/Slack and approve or reject this request.")
    print("This script will wait here until you do.")
    print()

    start_time = time.time()

    try:
        # This call BLOCKS until decision
        decision = client.pause_for_human(request)

        elapsed = time.time() - start_time

        print("-" * 60)
        print(f">>> pause_for_human() returned after {elapsed:.1f} seconds")
        print("-" * 60)
        print()

        if decision.status == RequestStatus.APPROVED:
            print(f"APPROVED by {decision.decided_by}")
            if decision.comment:
                print(f"Comment: {decision.comment}")
            print()
            print("In your agent code, execution would continue here.")

        elif decision.status == RequestStatus.REJECTED:
            print(f"REJECTED by {decision.decided_by}")
            if decision.comment:
                print(f"Reason: {decision.comment}")
            print()
            print("In your agent code, you would handle this rejection.")

        else:  # EXPIRED
            print("REQUEST EXPIRED")
            print("No decision was made before the request expired.")
            print()
            print("In your agent code, you would handle this timeout.")

    except DecisionTimeoutError as e:
        print("-" * 60)
        print(f">>> SDK TIMEOUT after {e.timeout_seconds} seconds")
        print("-" * 60)
        print()
        print("The SDK timeout was reached before a decision was made.")
        print(f"Request ID: {e.request_id}")
        print("The request may still be pending on the Gateway.")

    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    print()
    print("=" * 60)
    print("Test complete!")
    print("=" * 60)


if __name__ == "__main__":
    main()
