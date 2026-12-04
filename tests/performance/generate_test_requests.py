#!/usr/bin/env python3
"""
Test Data Generator for Performance Testing

Generates valid JWT tokens and realistic decision request payloads
for load testing the Lassare Gateway API.

Usage:
    python generate_test_requests.py --count 100 --urgency standard > payloads.json
"""

import argparse
import json
import os
import secrets
from datetime import datetime, timedelta
from typing import Any

import jwt

# Test configuration
TEST_COMPANY_ID = "comp_test"
TEST_PROJECT_ID = "proj_performance_test"
TEST_USER_EMAIL = "perf-test@lassare.com"
JWT_SECRET = os.getenv("JWT_SECRET", "test-secret-key-do-not-use-in-prod")


def generate_jwt_token(company_id: str = TEST_COMPANY_ID, expires_in_minutes: int = 60) -> str:
    """Generate a valid JWT token for API authentication"""
    now = datetime.utcnow()
    payload = {
        "sub": TEST_USER_EMAIL,
        "company_id": company_id,
        "iat": now,
        "exp": now + timedelta(minutes=expires_in_minutes),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def generate_decision_request_payload(
    urgency: str = "standard",
    approver_count: int = 1,
    include_callback: bool = False,
) -> dict[str, Any]:
    """Generate a realistic decision request payload"""

    # Random request ID suffix for uniqueness
    request_suffix = secrets.token_hex(8)

    # Generate approvers based on count
    approvers = [f"approver-{i}@lassare.com" for i in range(approver_count)]

    payload = {
        "projectId": TEST_PROJECT_ID,
        "title": f"Performance Test Request {request_suffix}",
        "description": f"Automated performance test - {urgency} urgency - {approver_count} approver(s)",
        "urgency": urgency,
        "assignees": approvers,
        "payload": {
            "test_type": "performance",
            "request_id": request_suffix,
            "timestamp": datetime.utcnow().isoformat(),
            "metadata": {
                "urgency": urgency,
                "approvers": approver_count,
            },
        },
    }

    # Add callback parameters if requested
    if include_callback:
        payload["callbackUrl"] = "https://webhook.site/test-callback"
        payload["callbackSecret"] = secrets.token_urlsafe(32)
        payload["callbackEvents"] = ["decided", "expired"]

    return payload


def generate_decision_payload(request_id: str, action: str = "approve", comment: str = None) -> dict[str, Any]:
    """Generate a decision submission payload"""
    payload = {
        "requestId": request_id,
        "action": action,
    }

    if comment:
        payload["comment"] = comment

    return payload


def generate_batch(
    count: int,
    urgency_distribution: dict[str, float] = None,
    approver_distribution: dict[int, float] = None,
    callback_percentage: float = 0.1,
) -> list[dict[str, Any]]:
    """
    Generate a batch of test request payloads

    Args:
        count: Number of requests to generate
        urgency_distribution: Dict mapping urgency -> probability (default: 70% standard, 20% critical, 10% extended)
        approver_distribution: Dict mapping approver_count -> probability (default: 80% single, 15% two, 5% three)
        callback_percentage: Percentage of requests with callbacks (default: 10%)

    Returns:
        List of request payloads with metadata
    """

    if urgency_distribution is None:
        urgency_distribution = {
            "standard": 0.7,
            "critical": 0.2,
            "extended": 0.1,
        }

    if approver_distribution is None:
        approver_distribution = {
            1: 0.8,
            2: 0.15,
            3: 0.05,
        }

    # Convert distributions to weighted choices
    urgency_choices = []
    urgency_weights = []
    for urgency, weight in urgency_distribution.items():
        urgency_choices.append(urgency)
        urgency_weights.append(weight)

    approver_choices = []
    approver_weights = []
    for approver_count, weight in approver_distribution.items():
        approver_choices.append(approver_count)
        approver_weights.append(weight)

    import random

    payloads = []
    for i in range(count):
        # Select urgency and approver count based on distribution
        urgency = random.choices(urgency_choices, urgency_weights)[0]
        approver_count = random.choices(approver_choices, approver_weights)[0]
        include_callback = random.random() < callback_percentage

        payload = generate_decision_request_payload(
            urgency=urgency,
            approver_count=approver_count,
            include_callback=include_callback,
        )

        payloads.append(
            {
                "index": i + 1,
                "payload": payload,
                "metadata": {
                    "urgency": urgency,
                    "approver_count": approver_count,
                    "has_callback": include_callback,
                },
            }
        )

    return payloads


def main():
    parser = argparse.ArgumentParser(description="Generate test data for performance testing")
    parser.add_argument("--count", type=int, default=100, help="Number of requests to generate")
    parser.add_argument(
        "--urgency",
        choices=["critical", "standard", "extended", "mixed"],
        default="mixed",
        help="Urgency level (mixed = distribution)",
    )
    parser.add_argument("--approvers", type=int, default=None, help="Fixed number of approvers (default: mixed)")
    parser.add_argument("--callback-pct", type=float, default=0.1, help="Percentage with callbacks (0.0-1.0)")
    parser.add_argument("--token-only", action="store_true", help="Only output JWT token")
    parser.add_argument("--output", choices=["json", "jsonl"], default="json", help="Output format")

    args = parser.parse_args()

    # Generate JWT token
    token = generate_jwt_token()

    if args.token_only:
        print(token)
        return

    # Generate payloads
    if args.urgency == "mixed":
        urgency_dist = {"standard": 0.7, "critical": 0.2, "extended": 0.1}
    else:
        urgency_dist = {args.urgency: 1.0}

    if args.approvers is None:
        approver_dist = {1: 0.8, 2: 0.15, 3: 0.05}
    else:
        approver_dist = {args.approvers: 1.0}

    batch = generate_batch(
        count=args.count,
        urgency_distribution=urgency_dist,
        approver_distribution=approver_dist,
        callback_percentage=args.callback_pct,
    )

    output = {
        "token": token,
        "api_base_url": "https://api-dev.lassare.com",
        "company_id": TEST_COMPANY_ID,
        "project_id": TEST_PROJECT_ID,
        "generated_at": datetime.utcnow().isoformat(),
        "count": len(batch),
        "requests": batch,
    }

    if args.output == "json":
        print(json.dumps(output, indent=2))
    else:  # jsonl
        for item in batch:
            print(json.dumps(item))


if __name__ == "__main__":
    main()
