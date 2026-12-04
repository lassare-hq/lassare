#!/usr/bin/env python3
"""
Customer integration test — tests the Lassare Python SDK end-to-end.

Simulates what a real customer would do:
  1. Connect to the Gateway via WebSocket
  2. Create an approval request via pause_for_human (blocks until decision)
  3. Print the result

Prerequisites:
  - pip install lassare
  - A Lassare API key (get from portal.lassare.com/settings/api-keys)
  - A project with at least one policy configured in the Portal
  - Approvers configured (Slack and/or email)

Usage:
    export LASSARE_API_KEY="lsk_prod_xxx..."
    export LASSARE_PROJECT_ID="proj_xxx"
    export LASSARE_POLICY_ID="pol_xxx"          # optional (uses default policy)
    python test_customer_flow.py
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lassare import (
    LassareClient,
    PauseRequest,
    RequestStatus,
    DecisionTimeoutError,
    Urgency,
)
from lassare.websocket_client import (
    WebSocketError,
    AuthenticationError,
    ConnectionError,
)


def main():
    api_key = os.environ.get("LASSARE_API_KEY")
    project_id = os.environ.get("LASSARE_PROJECT_ID")
    policy_id = os.environ.get("LASSARE_POLICY_ID")

    if not api_key:
        print("ERROR: LASSARE_API_KEY is required")
        print("  export LASSARE_API_KEY='lsk_prod_xxx...'")
        sys.exit(1)

    if not project_id:
        print("ERROR: LASSARE_PROJECT_ID is required")
        print("  export LASSARE_PROJECT_ID='proj_xxx'")
        print("  (Create a project in the Portal first)")
        sys.exit(1)

    print("=" * 60)
    print("Lassare SDK — Customer Integration Test (Python)")
    print("=" * 60)
    print(f"  Project:   {project_id}")
    print(f"  Policy:    {policy_id or '(default)'}")
    print()

    client = LassareClient(api_key=api_key)

    try:
        # ---- Step 1: Connect ----
        print("[1/3] Connecting to Gateway...")
        client.connect()
        print("  Connected!\n")

        # ---- Step 2: Create approval request (blocking) ----
        print("[2/3] Sending approval request via pause_for_human()")
        print("  Check your notifications and approve or reject...\n")

        start = time.time()
        request = PauseRequest(
            project_id=project_id,
            policy_id=policy_id,
            payload={
                "test": True,
                "source": "test_customer_flow.py",
                "amount": 15000,
                "currency": "USD",
                "description": "Integration test payment",
            },
            title="SDK Test: Approve $15,000 payment",
            description="This is an automated test of the Lassare Python SDK. Please approve or reject.",
            urgency=Urgency.STANDARD,
        )

        decision = client.pause_for_human(request, timeout=300)
        elapsed = time.time() - start

        # ---- Step 3: Print result ----
        print(f"[3/3] Got decision in {elapsed:.1f}s:")
        print(f"  Status:      {decision.status}")
        print(f"  Decided by:  {decision.decided_by}")
        print(f"  Request ID:  {decision.request_id}")
        if decision.comment:
            print(f"  Comment:     {decision.comment}")
        print()

        if decision.status == RequestStatus.APPROVED:
            print("  -> In production, your agent would proceed with the action.")
        elif decision.status == RequestStatus.REJECTED:
            print("  -> In production, your agent would abort or take an alternative path.")
        else:
            print("  -> Request expired without a decision.")

        print()
        print("=" * 60)
        print("Test passed!")
        print("=" * 60)

    except AuthenticationError:
        print("\nERROR: Authentication failed — check your API key")
        sys.exit(1)
    except ConnectionError as e:
        print(f"\nERROR: Connection failed — {e}")
        sys.exit(1)
    except DecisionTimeoutError as e:
        print(f"\nTIMEOUT: No response after {e.timeout_seconds}s")
        print("  Make sure you respond to the notification!")
        sys.exit(1)
    except WebSocketError as e:
        print(f"\nERROR: {e}")
        sys.exit(1)
    finally:
        client.disconnect()
        print("\nDisconnected.")


if __name__ == "__main__":
    main()
