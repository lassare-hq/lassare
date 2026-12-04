#!/usr/bin/env python3
"""
CloudWatch Metrics Query Tool

Query and export CloudWatch metrics for performance analysis.

Usage:
    python query_metrics.py --start "2025-11-09T00:00:00Z" --end "2025-11-09T01:00:00Z" --metric api.latency.p95
"""

import argparse
import json
from datetime import datetime, timedelta
from typing import Any

import boto3


def parse_timestamp(ts_str: str) -> datetime:
    """Parse ISO 8601 timestamp or relative time"""
    if ts_str.endswith("m"):
        # Relative: "60m" = 60 minutes ago
        minutes = int(ts_str[:-1])
        return datetime.utcnow() - timedelta(minutes=minutes)
    elif ts_str.endswith("h"):
        # Relative: "2h" = 2 hours ago
        hours = int(ts_str[:-1])
        return datetime.utcnow() - timedelta(hours=hours)
    else:
        # Absolute ISO 8601
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))


def query_cloudwatch_metric(
    metric_name: str,
    namespace: str = "Lassare/API",
    start_time: datetime = None,
    end_time: datetime = None,
    period: int = 60,
    statistic: str = "Average",
    dimensions: dict[str, str] = None,
    region: str = "us-east-1",
) -> list[dict[str, Any]]:
    """
    Query CloudWatch metrics

    Args:
        metric_name: Name of the metric (e.g., "api.latency.p95")
        namespace: CloudWatch namespace (default: Lassare/API)
        start_time: Start of time range (default: 1 hour ago)
        end_time: End of time range (default: now)
        period: Period in seconds (default: 60)
        statistic: Statistic to retrieve (Average, Sum, Maximum, etc.)
        dimensions: Metric dimensions as dict
        region: AWS region

    Returns:
        List of datapoints with timestamp and value
    """

    if start_time is None:
        start_time = datetime.utcnow() - timedelta(hours=1)

    if end_time is None:
        end_time = datetime.utcnow()

    cloudwatch = boto3.client("cloudwatch", region_name=region)

    # Build dimensions list
    dimension_list = []
    if dimensions:
        for name, value in dimensions.items():
            dimension_list.append({"Name": name, "Value": value})

    response = cloudwatch.get_metric_statistics(
        Namespace=namespace,
        MetricName=metric_name,
        Dimensions=dimension_list,
        StartTime=start_time,
        EndTime=end_time,
        Period=period,
        Statistics=[statistic],
    )

    # Sort by timestamp
    datapoints = sorted(response.get("Datapoints", []), key=lambda x: x["Timestamp"])

    return [
        {
            "timestamp": dp["Timestamp"].isoformat(),
            "value": dp.get(statistic, 0),
            "unit": dp.get("Unit", "None"),
        }
        for dp in datapoints
    ]


def query_multiple_metrics(
    metrics: list[dict[str, Any]],
    start_time: datetime,
    end_time: datetime,
    region: str = "us-east-1",
) -> dict[str, list[dict[str, Any]]]:
    """Query multiple metrics in parallel"""

    results = {}

    for metric_config in metrics:
        metric_name = metric_config["name"]
        namespace = metric_config.get("namespace", "Lassare/API")
        statistic = metric_config.get("statistic", "Average")
        dimensions = metric_config.get("dimensions", None)
        period = metric_config.get("period", 60)

        datapoints = query_cloudwatch_metric(
            metric_name=metric_name,
            namespace=namespace,
            start_time=start_time,
            end_time=end_time,
            period=period,
            statistic=statistic,
            dimensions=dimensions,
            region=region,
        )

        results[metric_name] = datapoints

    return results


def format_markdown_table(results: dict[str, list[dict[str, Any]]]) -> str:
    """Format results as markdown table"""

    if not results:
        return "No data found"

    # Get all unique timestamps
    all_timestamps = set()
    for datapoints in results.values():
        for dp in datapoints:
            all_timestamps.add(dp["timestamp"])

    sorted_timestamps = sorted(all_timestamps)

    # Build table header
    metric_names = list(results.keys())
    header = "| Timestamp | " + " | ".join(metric_names) + " |"
    separator = "|" + "|".join(["---"] * (len(metric_names) + 1)) + "|"

    # Build table rows
    rows = [header, separator]

    for ts in sorted_timestamps:
        row = f"| {ts} |"

        for metric_name in metric_names:
            # Find datapoint for this timestamp
            value = None
            for dp in results[metric_name]:
                if dp["timestamp"] == ts:
                    value = dp["value"]
                    break

            if value is not None:
                row += f" {value:.2f} |"
            else:
                row += " - |"

        rows.append(row)

    return "\n".join(rows)


def export_summary_stats(results: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, float]]:
    """Calculate summary statistics for each metric"""

    summary = {}

    for metric_name, datapoints in results.items():
        if not datapoints:
            summary[metric_name] = {
                "count": 0,
                "min": None,
                "max": None,
                "mean": None,
                "p50": None,
                "p95": None,
                "p99": None,
            }
            continue

        values = [dp["value"] for dp in datapoints]
        values.sort()

        count = len(values)

        summary[metric_name] = {
            "count": count,
            "min": min(values),
            "max": max(values),
            "mean": sum(values) / count,
            "p50": values[int(count * 0.50)] if count > 0 else None,
            "p95": values[int(count * 0.95)] if count > 0 else None,
            "p99": values[int(count * 0.99)] if count > 0 else None,
        }

    return summary


def main():
    parser = argparse.ArgumentParser(description="Query CloudWatch metrics for performance analysis")
    parser.add_argument("--start", required=True, help="Start time (ISO 8601 or relative like '60m', '2h')")
    parser.add_argument("--end", default=None, help="End time (ISO 8601 or relative, default: now)")
    parser.add_argument("--metric", action="append", help="Metric name to query (can specify multiple)")
    parser.add_argument("--namespace", default="Lassare/API", help="CloudWatch namespace")
    parser.add_argument("--statistic", default="Average", help="Statistic (Average, Sum, Maximum, etc.)")
    parser.add_argument("--period", type=int, default=60, help="Period in seconds")
    parser.add_argument("--dimension", action="append", help="Dimension as key=value (can specify multiple)")
    parser.add_argument("--region", default="us-east-1", help="AWS region")
    parser.add_argument("--format", choices=["json", "markdown", "summary"], default="json", help="Output format")
    parser.add_argument(
        "--preset", choices=["api-latency", "business-kpis", "notifications"], help="Use preset metric group"
    )

    args = parser.parse_args()

    # Parse timestamps
    start_time = parse_timestamp(args.start)
    end_time = parse_timestamp(args.end) if args.end else datetime.utcnow()

    # Parse dimensions
    dimensions = {}
    if args.dimension:
        for dim in args.dimension:
            key, value = dim.split("=", 1)
            dimensions[key] = value

    # Use preset or custom metrics
    if args.preset:
        metrics = get_preset_metrics(args.preset)
    else:
        if not args.metric:
            parser.error("Either --metric or --preset must be specified")

        metrics = [
            {
                "name": metric,
                "namespace": args.namespace,
                "statistic": args.statistic,
                "period": args.period,
                "dimensions": dimensions if dimensions else None,
            }
            for metric in args.metric
        ]

    # Query metrics
    results = query_multiple_metrics(metrics, start_time, end_time, region=args.region)

    # Output results
    if args.format == "json":
        output = {
            "start_time": start_time.isoformat(),
            "end_time": end_time.isoformat(),
            "metrics": results,
        }
        print(json.dumps(output, indent=2, default=str))

    elif args.format == "markdown":
        print("# CloudWatch Metrics Report\n")
        print(f"**Time Range**: {start_time.isoformat()} to {end_time.isoformat()}\n")
        print(format_markdown_table(results))

    elif args.format == "summary":
        summary = export_summary_stats(results)
        print("# Summary Statistics\n")
        print(f"**Time Range**: {start_time.isoformat()} to {end_time.isoformat()}\n")

        for metric_name, stats in summary.items():
            print(f"\n## {metric_name}\n")
            print(f"- **Count**: {stats['count']}")
            print(f"- **Min**: {stats['min']:.2f}" if stats["min"] is not None else "- **Min**: N/A")
            print(f"- **Max**: {stats['max']:.2f}" if stats["max"] is not None else "- **Max**: N/A")
            print(f"- **Mean**: {stats['mean']:.2f}" if stats["mean"] is not None else "- **Mean**: N/A")
            print(f"- **P50**: {stats['p50']:.2f}" if stats["p50"] is not None else "- **P50**: N/A")
            print(f"- **P95**: {stats['p95']:.2f}" if stats["p95"] is not None else "- **P95**: N/A")
            print(f"- **P99**: {stats['p99']:.2f}" if stats["p99"] is not None else "- **P99**: N/A")


def get_preset_metrics(preset: str) -> list[dict[str, Any]]:
    """Get preset metric configurations"""

    presets = {
        "api-latency": [
            {"name": "api.latency.p50", "statistic": "Average"},
            {"name": "api.latency.p95", "statistic": "Average"},
            {"name": "api.latency.p99", "statistic": "Average"},
        ],
        "business-kpis": [
            {"name": "decisions.approval_rate", "statistic": "Average"},
            {"name": "decisions.rejection_rate", "statistic": "Average"},
            {"name": "requests.timeout_rate", "statistic": "Average"},
            {"name": "requests.escalation_rate", "statistic": "Average"},
        ],
        "notifications": [
            {"name": "notification.delivery.latency", "statistic": "Average"},
            {"name": "notification.delivery.success_rate", "statistic": "Average"},
            {"name": "sqs.slack_notifications.depth", "statistic": "Average"},
            {"name": "sqs.email_notifications.depth", "statistic": "Average"},
        ],
    }

    return presets.get(preset, [])


if __name__ == "__main__":
    main()
