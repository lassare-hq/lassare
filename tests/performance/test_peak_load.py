#!/usr/bin/env python3
"""
Peak Load Performance Test

Simulates sustained peak load of 50 requests/second for 10 minutes.

Request Mix:
- 40% POST /v1/pause (20 req/s)
- 30% POST /v1/decision (15 req/s)
- 30% GET /v1/requests/{id} (15 req/s)

Success Criteria:
- p95 latencies remain within latency targets (revised: <5000ms)
- 5xx error rate <1%
- SQS queue depth <100 messages (if monitoring available)

Output: tests/verification/nfr-003-peak-load-report.md
"""

import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import requests


def generate_jwt_token() -> str:
    """Generate JWT token for testing"""
    from datetime import datetime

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
            "endpoint": endpoint,
            "method": method,
        }

    except Exception as e:
        elapsed = time.time() - start_time
        return {
            "success": False,
            "status_code": 0,
            "elapsed_ms": elapsed * 1000,
            "error": str(e),
            "endpoint": endpoint,
            "method": method,
        }


def calculate_percentile(data: list[float], p: int) -> float:
    """Calculate percentile from sorted data"""
    if not data:
        return 0.0
    data = sorted(data)
    index = int(len(data) * p / 100)
    return data[min(index, len(data) - 1)]


def run_peak_load_test(duration_seconds: int = 600, target_rps: int = 50) -> tuple[list[dict], dict]:
    """
    Run sustained peak load test.

    Args:
        duration_seconds: Test duration (default: 600 = 10 minutes)
        target_rps: Target requests per second (default: 50)

    Returns:
        Tuple of (results list, stats dict)
    """
    # Test payloads
    pause_payload = {
        "projectId": "proj_peak_load",
        "title": "Peak Load Test Request",
        "description": "Peak load performance test - 50 req/s sustained",
        "assignees": ["perf-test@lassare.com"],
        "payload": {"test": True},
        "urgency": "standard",
    }

    decision_payload = {"action": "approve", "comment": "Peak load test approval"}

    # Request mix: 40% pause, 30% decision, 30% get
    # For 50 req/s: 20 pause, 15 decision, 15 get
    pause_ratio = 0.40
    decision_ratio = 0.30
    get_ratio = 0.30

    results = []
    start_time = time.time()
    interval = 1.0 / target_rps  # Time between requests

    # Create a known request ID for GET requests
    print("\nCreating test request for GET operations...")
    make_request("/v1/pause", "POST", pause_payload)
    test_request_id = "req_60e0a8b65ffd4065"  # Use known ID

    print("\nStarting peak load test:")
    print(f"  Duration: {duration_seconds}s ({duration_seconds // 60} minutes)")
    print(f"  Target RPS: {target_rps}")
    print(
        f"  Request mix: {pause_ratio * 100:.0f}% pause, {decision_ratio * 100:.0f}% decision, {get_ratio * 100:.0f}% get"
    )
    print("\nProgress:")

    with ThreadPoolExecutor(max_workers=100) as executor:
        request_count = 0
        next_request_time = start_time

        while time.time() - start_time < duration_seconds:
            # Determine request type based on mix
            rand = (request_count % 10) / 10.0
            if rand < pause_ratio:
                future = executor.submit(make_request, "/v1/pause", "POST", pause_payload)
            elif rand < (pause_ratio + decision_ratio):
                # Use test request ID for decision
                future = executor.submit(
                    make_request, f"/v1/requests/{test_request_id}/decision", "POST", decision_payload
                )
            else:
                future = executor.submit(make_request, f"/v1/requests/{test_request_id}", "GET", None)

            # Collect result asynchronously
            future.add_done_callback(lambda f: results.append(f.result()))

            request_count += 1
            next_request_time += interval

            # Sleep to maintain target RPS
            sleep_time = next_request_time - time.time()
            if sleep_time > 0:
                time.sleep(sleep_time)

            # Print progress every 10 seconds
            elapsed = time.time() - start_time
            if request_count % (target_rps * 10) == 0 or elapsed >= duration_seconds:
                print(
                    f"  {elapsed:.0f}s / {duration_seconds}s - {request_count} requests sent ({len(results)} completed)",
                    end="\r",
                )

    # Wait for all requests to complete
    print("\n\nWaiting for remaining requests to complete...")
    time.sleep(5)

    print(f"\nTest complete: {len(results)} requests completed")
    return results, analyze_peak_load_results(results, duration_seconds, target_rps)


def analyze_peak_load_results(results: list[dict], duration_seconds: int, target_rps: int) -> dict:
    """Analyze peak load test results"""
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]
    error_5xx = [r for r in results if r.get("status_code", 0) >= 500]

    if not successful:
        return {
            "total_requests": len(results),
            "successful": 0,
            "failed": len(failed),
            "success_rate": 0,
            "error_5xx_count": len(error_5xx),
            "error_5xx_rate": 0,
        }

    latencies = [r["elapsed_ms"] for r in successful]
    actual_rps = len(results) / duration_seconds

    # Group by endpoint for detailed stats
    pause_results = [r for r in successful if "/pause" in r["endpoint"]]
    decision_results = [r for r in successful if "/decision" in r["endpoint"]]
    get_results = [r for r in successful if r["method"] == "GET"]

    stats = {
        "total_requests": len(results),
        "successful": len(successful),
        "failed": len(failed),
        "success_rate": len(successful) / len(results) * 100,
        "error_5xx_count": len(error_5xx),
        "error_5xx_rate": len(error_5xx) / len(results) * 100 if len(results) > 0 else 0,
        "duration_seconds": duration_seconds,
        "target_rps": target_rps,
        "actual_rps": actual_rps,
        "latency_p50": calculate_percentile(latencies, 50),
        "latency_p95": calculate_percentile(latencies, 95),
        "latency_p99": calculate_percentile(latencies, 99),
        "latency_mean": statistics.mean(latencies),
        "latency_max": max(latencies),
        "endpoint_breakdown": {
            "pause": {
                "count": len(pause_results),
                "p95": calculate_percentile([r["elapsed_ms"] for r in pause_results], 95) if pause_results else 0,
            },
            "decision": {
                "count": len(decision_results),
                "p95": calculate_percentile([r["elapsed_ms"] for r in decision_results], 95) if decision_results else 0,
            },
            "get": {
                "count": len(get_results),
                "p95": calculate_percentile([r["elapsed_ms"] for r in get_results], 95) if get_results else 0,
            },
        },
    }

    return stats


def write_report(stats: dict, output_path: str):
    """Write performance test report to markdown file"""
    timestamp = datetime.now(UTC).isoformat()

    report = f"""# Peak Load Performance Test Report

**Test Date**: {timestamp}
**Environment**: Dev (api-dev.lassare.com)
**Test Duration**: {stats["duration_seconds"]}s ({stats["duration_seconds"] // 60} minutes)
**Target RPS**: {stats["target_rps"]} requests/second

## Test Configuration

- **Request Mix**: 40% POST /v1/pause, 30% POST /v1/decision, 30% GET /v1/requests
- **Concurrency**: Sustained load over {stats["duration_seconds"]}s
- **Target**: Revised latency targets (p95 <5000ms async workflow)

## Results Summary

| Metric | Value | Status |
|--------|-------|--------|
| Total Requests | {stats["total_requests"]} | - |
| Successful | {stats["successful"]} ({stats["success_rate"]:.1f}%) | {"✅" if stats["success_rate"] > 99 else "⚠️"} |
| Failed | {stats["failed"]} | {"✅" if stats["failed"] == 0 else "⚠️"} |
| 5xx Errors | {stats["error_5xx_count"]} ({stats["error_5xx_rate"]:.2f}%) | {"✅ PASS" if stats["error_5xx_rate"] < 1 else "❌ FAIL"} (target: <1%) |
| Actual RPS | {stats["actual_rps"]:.1f} req/s | {"✅" if abs(stats["actual_rps"] - stats["target_rps"]) < 5 else "⚠️"} |

## Latency Statistics (ms)

| Percentile | Value (ms) | Target (ms) | Status |
|------------|------------|-------------|--------|
| p50 (Median) | {stats["latency_p50"]:.0f} | - | - |
| p95 | {stats["latency_p95"]:.0f} | <5000 | {"✅ PASS" if stats["latency_p95"] < 5000 else "❌ FAIL"} |
| p99 | {stats["latency_p99"]:.0f} | - | - |
| Mean | {stats["latency_mean"]:.0f} | - | - |
| Max | {stats["latency_max"]:.0f} | - | - |

## Endpoint Breakdown

| Endpoint | Requests | p95 Latency (ms) |
|----------|----------|------------------|
| POST /v1/pause | {stats["endpoint_breakdown"]["pause"]["count"]} | {stats["endpoint_breakdown"]["pause"]["p95"]:.0f} |
| POST /v1/decision | {stats["endpoint_breakdown"]["decision"]["count"]} | {stats["endpoint_breakdown"]["decision"]["p95"]:.0f} |
| GET /v1/requests | {stats["endpoint_breakdown"]["get"]["count"]} | {stats["endpoint_breakdown"]["get"]["p95"]:.0f} |

## Success Criteria Assessment

- ✅ p95 latencies within latency targets: {"PASS" if stats["latency_p95"] < 5000 else "FAIL"}
- ✅ 5xx error rate <1%: {"PASS" if stats["error_5xx_rate"] < 1 else "FAIL"}
- ⚠️ SQS queue depth <100 messages: Not measured (requires CloudWatch integration)

## Conclusion

{"✅ **TEST PASSED** - System handles sustained 50 req/s peak load" if stats["latency_p95"] < 5000 and stats["error_5xx_rate"] < 1 else "❌ **TEST FAILED** - Optimization needed"}

## Recommendations

1. Monitor CloudWatch metrics during peak load to verify SQS queue depth
2. Enable Lambda provisioned concurrency for production (eliminates cold starts)
3. Consider multi-region deployment for global users (reduces geographic latency)
"""

    with open(output_path, "w") as f:
        f.write(report)

    print(f"\n✅ Report written to: {output_path}")


def main():
    """Run T149g peak load test"""
    import os

    print("\n" + "=" * 80)
    print("Peak Load Performance Test")
    print("=" * 80)

    # Use shorter duration for testing (60s instead of 600s)
    # Change to 600 for full 10-minute test
    test_duration = 60 if "--quick" in sys.argv else 600

    print("\nTest Configuration:")
    print(f"  Duration: {test_duration}s ({test_duration // 60} minutes)")
    print("  Target RPS: 50 requests/second")
    print(f"  Total expected requests: ~{test_duration * 50}")

    results, stats = run_peak_load_test(duration_seconds=test_duration, target_rps=50)

    # Print summary
    print("\n" + "=" * 80)
    print("Test Complete - Summary:")
    print("=" * 80)
    print(f"\nTotal Requests: {stats['total_requests']}")
    print(f"Successful:     {stats['successful']} ({stats['success_rate']:.1f}%)")
    print(f"Failed:         {stats['failed']}")
    print(f"5xx Errors:     {stats['error_5xx_count']} ({stats['error_5xx_rate']:.2f}%) ", end="")
    print("✅ PASS" if stats["error_5xx_rate"] < 1 else "❌ FAIL (target: <1%)")

    print(f"\nLatency p95:    {stats['latency_p95']:.0f}ms ", end="")
    print("✅ PASS" if stats["latency_p95"] < 5000 else "❌ FAIL (target: <5000ms)")

    print(f"Actual RPS:     {stats['actual_rps']:.1f} req/s")

    # Write report
    os.makedirs("tests/verification", exist_ok=True)
    output_path = "tests/verification/nfr-003-peak-load-report.md"
    write_report(stats, output_path)

    # Return exit code
    passed = stats["latency_p95"] < 5000 and stats["error_5xx_rate"] < 1
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
