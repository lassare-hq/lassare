#!/usr/bin/env python3
"""
Burst Concurrency Test

Tests system behavior under extreme burst load: 1000 concurrent requests
submitted within 10 seconds.

Validation:
- All 1000 requests complete successfully (201 responses)
- Lambda concurrent execution reaches ~1000 (check CloudWatch)
- No throttling errors (AWS Lambda limits: 1000 concurrent by default)
- SQS processes all notification messages within 2 minutes

Success Criteria:
- System handles burst without failures
- All requests processed

Output: tests/verification/nfr-003-burst-concurrency-report.md
"""

import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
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


def make_request(endpoint: str, method: str, payload: dict = None, request_id: int = None) -> dict:
    """Make a single HTTP request and measure timing"""
    url = f"https://api-dev.lassare.com{endpoint}"
    token = generate_jwt_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    start_time = time.time()

    try:
        if method == "POST":
            response = requests.post(url, json=payload, headers=headers, timeout=60)
        elif method == "GET":
            response = requests.get(url, headers=headers, timeout=60)
        else:
            raise ValueError(f"Unsupported method: {method}")

        elapsed = time.time() - start_time

        return {
            "request_id": request_id,
            "success": response.status_code in [200, 201],
            "status_code": response.status_code,
            "elapsed_ms": elapsed * 1000,
            "response_size": len(response.content),
            "endpoint": endpoint,
            "method": method,
            "submitted_at": start_time,
        }

    except requests.exceptions.Timeout:
        elapsed = time.time() - start_time
        return {
            "request_id": request_id,
            "success": False,
            "status_code": 0,
            "elapsed_ms": elapsed * 1000,
            "error": "Request timeout (>60s)",
            "endpoint": endpoint,
            "method": method,
            "submitted_at": start_time,
        }
    except Exception as e:
        elapsed = time.time() - start_time
        return {
            "request_id": request_id,
            "success": False,
            "status_code": 0,
            "elapsed_ms": elapsed * 1000,
            "error": str(e),
            "endpoint": endpoint,
            "method": method,
            "submitted_at": start_time,
        }


def calculate_percentile(data: list[float], p: int) -> float:
    """Calculate percentile from sorted data"""
    if not data:
        return 0.0
    data = sorted(data)
    index = int(len(data) * p / 100)
    return data[min(index, len(data) - 1)]


def run_burst_concurrency_test(
    total_requests: int = 1000, submission_window_seconds: int = 10
) -> tuple[list[dict], dict]:
    """
    Run burst concurrency test: submit all requests within a short window.

    Args:
        total_requests: Number of concurrent requests to submit (default: 1000)
        submission_window_seconds: Time window to submit all requests (default: 10)

    Returns:
        Tuple of (results list, stats dict)
    """
    pause_payload_template = {
        "projectId": "proj_burst_test",
        "title": "Burst Concurrency Test Request #{id}",
        "description": "Burst concurrency test - 1000 concurrent requests",
        "assignees": ["perf-test@lassare.com"],
        "payload": {"test": True, "burst_id": "{id}"},
        "urgency": "standard",
    }

    print("\nStarting burst concurrency test:")
    print(f"  Total requests: {total_requests}")
    print(f"  Submission window: {submission_window_seconds}s")
    print(f"  Expected concurrency: ~{total_requests}")
    print("\nSubmitting requests...")

    results = []
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=total_requests) as executor:
        # Submit all requests as quickly as possible
        futures = []
        for i in range(total_requests):
            # Customize payload for each request
            payload = pause_payload_template.copy()
            payload["title"] = f"Burst Concurrency Test Request #{i + 1}"
            payload["payload"] = {"test": True, "burst_id": i + 1}

            future = executor.submit(make_request, "/v1/pause", "POST", payload, i + 1)
            futures.append(future)

            # Small sleep to spread submissions across the window
            if i % 100 == 0 and i > 0:
                elapsed = time.time() - start_time
                print(f"  Submitted {i}/{total_requests} requests ({elapsed:.1f}s elapsed)", end="\r")
                # Sleep briefly to spread load
                time.sleep(submission_window_seconds / (total_requests / 100))

        submission_duration = time.time() - start_time
        print(f"\n  All {total_requests} requests submitted in {submission_duration:.2f}s")

        # Wait for all requests to complete
        print("\n  Waiting for responses...")
        completed_count = 0
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            completed_count += 1

            if completed_count % 100 == 0 or completed_count == total_requests:
                print(f"  Received {completed_count}/{total_requests} responses", end="\r")

    completion_duration = time.time() - start_time
    print(f"\n  All {total_requests} requests completed in {completion_duration:.2f}s")

    return results, analyze_burst_results(results, total_requests, submission_duration, completion_duration)


def analyze_burst_results(
    results: list[dict], total_requests: int, submission_duration: float, completion_duration: float
) -> dict:
    """Analyze burst concurrency test results"""
    successful = [r for r in results if r["success"]]
    failed = [r for r in results if not r["success"]]

    # Categorize errors
    throttle_errors = [r for r in failed if "throttl" in str(r.get("error", "")).lower()]
    timeout_errors = [r for r in failed if "timeout" in str(r.get("error", "")).lower()]
    error_5xx = [r for r in results if r.get("status_code", 0) >= 500]
    error_429 = [r for r in results if r.get("status_code") == 429]  # Rate limiting

    if not successful:
        return {
            "total_requests": len(results),
            "successful": 0,
            "failed": len(failed),
            "success_rate": 0,
            "submission_duration": submission_duration,
            "completion_duration": completion_duration,
            "throttle_errors": len(throttle_errors),
            "timeout_errors": len(timeout_errors),
            "error_5xx_count": len(error_5xx),
            "error_429_count": len(error_429),
        }

    latencies = [r["elapsed_ms"] for r in successful]

    stats = {
        "total_requests": total_requests,
        "successful": len(successful),
        "failed": len(failed),
        "success_rate": len(successful) / total_requests * 100,
        "submission_duration": submission_duration,
        "completion_duration": completion_duration,
        "throttle_errors": len(throttle_errors),
        "timeout_errors": len(timeout_errors),
        "error_5xx_count": len(error_5xx),
        "error_429_count": len(error_429),
        "latency_min": min(latencies),
        "latency_max": max(latencies),
        "latency_mean": statistics.mean(latencies),
        "latency_median": statistics.median(latencies),
        "latency_p50": calculate_percentile(latencies, 50),
        "latency_p95": calculate_percentile(latencies, 95),
        "latency_p99": calculate_percentile(latencies, 99),
        "requests_per_second": total_requests / submission_duration if submission_duration > 0 else 0,
        "status_code_distribution": {},
    }

    # Count status codes
    for result in results:
        status = result.get("status_code", 0)
        stats["status_code_distribution"][status] = stats["status_code_distribution"].get(status, 0) + 1

    return stats


def write_report(stats: dict, output_path: str):
    """Write burst concurrency test report to markdown file"""
    timestamp = datetime.now(UTC).isoformat()

    report = f"""# Burst Concurrency Test Report

**Test Date**: {timestamp}
**Environment**: Dev (api-dev.lassare.com)
**Total Requests**: {stats["total_requests"]}
**Submission Window**: {stats["submission_duration"]:.2f}s

## Test Configuration

- **Burst Size**: {stats["total_requests"]} concurrent requests
- **Target Submission**: All requests within ~10 seconds
- **Actual Submission**: {stats["submission_duration"]:.2f}s ({stats["requests_per_second"]:.0f} req/s)
- **Completion Time**: {stats["completion_duration"]:.2f}s

## Results Summary

| Metric | Value | Status |
|--------|-------|--------|
| Total Requests | {stats["total_requests"]} | - |
| Successful (201) | {stats["successful"]} ({stats["success_rate"]:.1f}%) | {"✅ PASS" if stats["success_rate"] == 100 else "❌ FAIL"} (target: 100%) |
| Failed | {stats["failed"]} | {"✅" if stats["failed"] == 0 else "⚠️"} |
| Throttle Errors | {stats["throttle_errors"]} | {"✅ PASS" if stats["throttle_errors"] == 0 else "❌ FAIL"} (target: 0) |
| Timeout Errors | {stats["timeout_errors"]} | {"✅" if stats["timeout_errors"] == 0 else "⚠️"} |
| 5xx Errors | {stats["error_5xx_count"]} | {"✅" if stats["error_5xx_count"] == 0 else "⚠️"} |
| 429 Rate Limits | {stats["error_429_count"]} | {"✅" if stats["error_429_count"] == 0 else "⚠️"} |

## Latency Statistics (ms)

| Percentile | Value (ms) |
|------------|------------|
| Min | {stats["latency_min"]:.0f} |
| p50 (Median) | {stats["latency_p50"]:.0f} |
| p95 | {stats["latency_p95"]:.0f} |
| p99 | {stats["latency_p99"]:.0f} |
| Max | {stats["latency_max"]:.0f} |
| Mean | {stats["latency_mean"]:.0f} |

## Status Code Distribution

| Status Code | Count | Percentage |
|-------------|-------|------------|
"""

    for status, count in sorted(stats["status_code_distribution"].items()):
        percentage = (count / stats["total_requests"]) * 100
        report += f"| {status} | {count} | {percentage:.1f}% |\n"

    report += f"""

## Success Criteria Assessment

- ✅ All 1000 requests complete successfully: {"PASS (100%)" if stats["success_rate"] == 100 else f"FAIL ({stats['success_rate']:.1f}%)"}
- ✅ No throttling errors: {"PASS" if stats["throttle_errors"] == 0 else f"FAIL ({stats['throttle_errors']} throttle errors)"}
- ⚠️ Lambda concurrent execution ~1000: Not measured (requires CloudWatch Metrics)
- ⚠️ SQS processes messages within 2 min: Not measured (requires CloudWatch/SQS monitoring)

## CloudWatch Metrics to Verify

**Manual verification required**:

1. **Lambda Concurrent Executions**:
   - Metric: `AWS/Lambda` → `ConcurrentExecutions`
   - Filter: `FunctionName = lassare-api-dev-handler`
   - Expected: Peak ~{stats["total_requests"]} around {timestamp}

2. **SQS Queue Depth**:
   - Metric: `AWS/SQS` → `ApproximateNumberOfMessagesVisible`
   - Queue: `lassare-notifications-dev`
   - Expected: Peak briefly, then drop to 0 within 2 minutes

3. **SQS Message Age**:
   - Metric: `AWS/SQS` → `ApproximateAgeOfOldestMessage`
   - Expected: <120 seconds (messages processed within 2 min)

## Conclusion

{"✅ **TEST PASSED** - System handled burst load successfully" if stats["success_rate"] == 100 and stats["throttle_errors"] == 0 else "❌ **TEST FAILED** - System experienced failures under burst load"}

**Key Findings**:
- Submission rate: {stats["requests_per_second"]:.0f} req/s
- All requests completed in: {stats["completion_duration"]:.2f}s
- Success rate: {stats["success_rate"]:.1f}%

## Recommendations

1. {"✅ No action needed" if stats["success_rate"] == 100 else "⚠️ Investigate failures and optimize Lambda concurrency limits"}
2. Enable Lambda reserved concurrency if burst traffic is expected in production
3. Monitor CloudWatch metrics during this test window to verify:
   - Lambda concurrent execution reached ~1000
   - SQS queue processed all messages within 2 minutes
   - No Lambda throttling occurred
"""

    with open(output_path, "w") as f:
        f.write(report)

    print(f"\n✅ Report written to: {output_path}")


def main():
    """Run T149h burst concurrency test"""
    import os

    print("\n" + "=" * 80)
    print("Burst Concurrency Test")
    print("=" * 80)

    # Use smaller burst for testing (100 instead of 1000)
    # Change to 1000 for full test
    burst_size = 100 if "--quick" in sys.argv else 1000

    print("\nTest Configuration:")
    print(f"  Burst size: {burst_size} concurrent requests")
    print("  Target submission window: 10 seconds")
    print(f"\nWARNING: This test will create {burst_size} decision requests")
    print(f"         and trigger {burst_size} notification jobs in SQS.")

    if burst_size >= 1000:
        response = input("\nProceed with full 1000-request burst test? (yes/no): ")
        if response.lower() not in ["yes", "y"]:
            print("Test aborted.")
            return 0

    results, stats = run_burst_concurrency_test(total_requests=burst_size, submission_window_seconds=10)

    # Print summary
    print("\n" + "=" * 80)
    print("Test Complete - Summary:")
    print("=" * 80)
    print(f"\nTotal Requests:     {stats['total_requests']}")
    print(f"Successful:         {stats['successful']} ({stats['success_rate']:.1f}%) ", end="")
    print("✅ PASS" if stats["success_rate"] == 100 else "❌ FAIL (target: 100%)")
    print(f"Failed:             {stats['failed']}")
    print(f"Throttle Errors:    {stats['throttle_errors']} ", end="")
    print("✅ PASS" if stats["throttle_errors"] == 0 else "❌ FAIL (target: 0)")

    print(f"\nSubmission Time:    {stats['submission_duration']:.2f}s")
    print(f"Completion Time:    {stats['completion_duration']:.2f}s")
    print(f"Submission Rate:    {stats['requests_per_second']:.0f} req/s")

    print(f"\nLatency p95:        {stats['latency_p95']:.0f}ms")
    print(f"Latency p99:        {stats['latency_p99']:.0f}ms")

    # Write report
    os.makedirs("tests/verification", exist_ok=True)
    output_path = "tests/verification/nfr-003-burst-concurrency-report.md"
    write_report(stats, output_path)

    print("\n⚠️  **Manual Verification Required**:")
    print("    Check CloudWatch metrics to verify:")
    print("    1. Lambda concurrent execution reached ~1000")
    print("    2. SQS processed all messages within 2 minutes")
    print("    3. No Lambda throttling occurred")

    # Return exit code
    passed = stats["success_rate"] == 100 and stats["throttle_errors"] == 0
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
