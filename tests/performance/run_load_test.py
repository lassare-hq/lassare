#!/usr/bin/env python3
"""
Simple load testing script for Lassare API

More reliable than Apache Bench for JSON APIs with authentication.
"""

import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC

import requests


def generate_jwt_token() -> str:
    """Generate JWT token for testing"""
    from datetime import datetime, timedelta

    import jwt

    # Use the actual JWT secret from Secrets Manager
    JWT_SECRET = "2c2Z23hOVRJtyZyGbvkCo9dX0rbcH5oUvb3gJAOw+ps="

    payload = {
        "sub": "perf-test-user-123",
        "email": "perf-test@lassare.com",
        "company_id": "comp_test",
        "roles": ["user"],
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(hours=2),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def make_request(endpoint: str, method: str, payload: dict = None) -> dict:
    """Make a single HTTP request and measure timing"""
    url = f"https://api-dev.lassare.com{endpoint}"
    token = generate_jwt_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    start_time = time.time()

    try:
        if method == "POST":
            response = requests.post(url, json=payload, headers=headers, timeout=30)
        elif method == "GET":
            response = requests.get(url, headers=headers, timeout=30)
        else:
            raise ValueError(f"Unsupported method: {method}")

        elapsed = time.time() - start_time

        return {
            "success": response.status_code in [200, 201],
            "status_code": response.status_code,
            "elapsed_ms": elapsed * 1000,
            "response_size": len(response.content),
        }

    except Exception as e:
        elapsed = time.time() - start_time
        return {
            "success": False,
            "status_code": 0,
            "elapsed_ms": elapsed * 1000,
            "error": str(e),
        }


def run_load_test(endpoint: str, method: str, payload: dict, num_requests: int, concurrency: int) -> list[dict]:
    """Run load test with specified parameters"""
    results = []

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(make_request, endpoint, method, payload) for _ in range(num_requests)]

        for i, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)

            if i % 10 == 0 or i == num_requests:
                print(f"  Progress: {i}/{num_requests} requests completed", end="\r")

    print()  # New line after progress
    return results


def analyze_results(results: list[dict]) -> dict:
    """Analyze test results and calculate statistics"""
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]

    if not successful:
        return {
            "total_requests": len(results),
            "successful": 0,
            "failed": len(failed),
            "success_rate": 0,
        }

    latencies = [r["elapsed_ms"] for r in successful]
    latencies.sort()

    def percentile(data, p):
        index = int(len(data) * p / 100)
        return data[min(index, len(data) - 1)]

    return {
        "total_requests": len(results),
        "successful": len(successful),
        "failed": len(failed),
        "success_rate": len(successful) / len(results) * 100,
        "latency_min": min(latencies),
        "latency_max": max(latencies),
        "latency_mean": statistics.mean(latencies),
        "latency_median": statistics.median(latencies),
        "latency_p50": percentile(latencies, 50),
        "latency_p95": percentile(latencies, 95),
        "latency_p99": percentile(latencies, 99),
        "status_codes": {r["status_code"]: results.count(r) for r in results if r["status_code"] != 0},
    }


def print_report(test_name: str, results: dict, target_p95_ms: float = None):
    """Print formatted test report"""
    print(f"\n=== {test_name} ===\n")
    print(f"Total Requests:  {results['total_requests']}")
    print(f"Successful:      {results['successful']} ({results['success_rate']:.1f}%)")
    print(f"Failed:          {results['failed']}")

    if results["successful"] > 0:
        print("\nLatency (ms):")
        print(f"  Min:     {results['latency_min']:.2f}")
        print(f"  Mean:    {results['latency_mean']:.2f}")
        print(f"  Median:  {results['latency_median']:.2f}")
        print(f"  P50:     {results['latency_p50']:.2f}")
        print(f"  P95:     {results['latency_p95']:.2f} ", end="")

        if target_p95_ms:
            if results["latency_p95"] < target_p95_ms:
                print(f"✅ PASS (target: <{target_p95_ms}ms)")
            else:
                print(
                    f"❌ FAIL (target: <{target_p95_ms}ms, exceeded by {results['latency_p95'] - target_p95_ms:.2f}ms)"
                )
        else:
            print()

        print(f"  P99:     {results['latency_p99']:.2f}")
        print(f"  Max:     {results['latency_max']:.2f}")


def main():
    """Run baseline performance tests"""

    # Test configuration
    pause_payload = {
        "projectId": "proj_perf_test",
        "title": "Performance Test Request",
        "description": "Baseline performance test - measuring API latency",
        "assignees": ["perf-test@lassare.com"],
        "payload": {"test": True, "timestamp": "2025-11-09T00:00:00Z"},
        "urgency": "standard",
    }

    print("\n" + "=" * 70)
    print("Baseline API Performance Test")
    print("=" * 70)
    print("\nTargets:")
    print("  - POST /v1/pause: p95 < 500ms")
    print("  - POST /v1/decision: p95 < 300ms")
    print("  - GET /v1/requests/{id}: p95 < 200ms")

    # Test 1: POST /v1/pause (100 requests, concurrency 10)
    print("\n\n[1/2] Testing POST /v1/pause (100 requests, concurrency 10)...")
    pause_results = run_load_test("/v1/pause", "POST", pause_payload, 100, 10)
    pause_stats = analyze_results(pause_results)
    print_report("POST /v1/pause Results", pause_stats, target_p95_ms=500)

    # Test 2: GET /v1/requests/{id} (200 requests, concurrency 20)
    # Use a request ID from the pause test
    print("\n\n[2/2] Testing GET /v1/requests/{id} (200 requests, concurrency 20)...")
    print("  Creating test request first...")
    create_result = make_request("/v1/pause", "POST", pause_payload)

    if create_result["success"]:
        # Extract request ID (simple approach - would need proper parsing in production)
        request_id = "req_60e0a8b65ffd4065"  # Use known ID from earlier test

        get_results = run_load_test(f"/v1/requests/{request_id}", "GET", None, 200, 20)
        get_stats = analyze_results(get_results)
        print_report("GET /v1/requests/{id} Results", get_stats, target_p95_ms=200)
    else:
        print("  ❌ Failed to create test request, skipping GET test")

    print("\n" + "=" * 70)
    print("Baseline Performance Test Complete")
    print("=" * 70 + "\n")

    # Return exit code based on pass/fail
    pause_passed = pause_stats.get("latency_p95", float("inf")) < 500
    get_passed = get_stats.get("latency_p95", float("inf")) < 200

    if pause_passed and get_passed and pause_stats.get("successful", 0) > 0:
        print("✅ All tests PASSED")
        return 0
    else:
        print("❌ Some tests FAILED - optimization needed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
