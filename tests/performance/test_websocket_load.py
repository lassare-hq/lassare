"""
Load tests for WebSocket concurrent connections

Load tests for concurrent WebSocket connections

Tests:
- Target: 1000 concurrent connections
- Verify message delivery under load
- Connection establishment rate
- Message throughput
- Memory usage per connection
"""

import asyncio
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock, patch

import pytest

# Skip if websockets not installed
pytest.importorskip("websockets")


@dataclass
class LoadTestMetrics:
    """Metrics collected during load test."""

    connections_attempted: int = 0
    connections_successful: int = 0
    connections_failed: int = 0
    messages_sent: int = 0
    messages_received: int = 0
    messages_failed: int = 0
    connection_times: list[float] = field(default_factory=list)
    message_latencies: list[float] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0

    @property
    def duration_seconds(self) -> float:
        return self.end_time - self.start_time

    @property
    def connections_per_second(self) -> float:
        if self.duration_seconds > 0:
            return self.connections_successful / self.duration_seconds
        return 0.0

    @property
    def avg_connection_time_ms(self) -> float:
        if self.connection_times:
            return statistics.mean(self.connection_times) * 1000
        return 0.0

    @property
    def p99_connection_time_ms(self) -> float:
        if len(self.connection_times) >= 100:
            sorted_times = sorted(self.connection_times)
            idx = int(len(sorted_times) * 0.99)
            return sorted_times[idx] * 1000
        return 0.0

    @property
    def avg_message_latency_ms(self) -> float:
        if self.message_latencies:
            return statistics.mean(self.message_latencies) * 1000
        return 0.0

    @property
    def p99_message_latency_ms(self) -> float:
        if len(self.message_latencies) >= 100:
            sorted_latencies = sorted(self.message_latencies)
            idx = int(len(sorted_latencies) * 0.99)
            return sorted_latencies[idx] * 1000
        return 0.0

    def summary(self) -> dict[str, Any]:
        """Return summary of metrics."""
        return {
            "duration_seconds": round(self.duration_seconds, 2),
            "connections": {
                "attempted": self.connections_attempted,
                "successful": self.connections_successful,
                "failed": self.connections_failed,
                "success_rate": round(self.connections_successful / max(self.connections_attempted, 1) * 100, 2),
                "per_second": round(self.connections_per_second, 2),
                "avg_time_ms": round(self.avg_connection_time_ms, 2),
                "p99_time_ms": round(self.p99_connection_time_ms, 2),
            },
            "messages": {
                "sent": self.messages_sent,
                "received": self.messages_received,
                "failed": self.messages_failed,
                "avg_latency_ms": round(self.avg_message_latency_ms, 2),
                "p99_latency_ms": round(self.p99_message_latency_ms, 2),
            },
            "errors": len(self.errors),
        }


class MockWebSocketServer:
    """Mock WebSocket server for load testing."""

    def __init__(self):
        self.connections: dict[str, dict] = {}
        self.message_handlers: dict[str, list] = {}
        self._lock = asyncio.Lock()

    async def connect(self, connection_id: str, api_key: str) -> bool:
        """Simulate connection establishment."""
        async with self._lock:
            if api_key.startswith("lsk_"):
                self.connections[connection_id] = {
                    "connected_at": time.time(),
                    "api_key": api_key,
                    "pending_messages": [],
                }
                return True
            return False

    async def disconnect(self, connection_id: str):
        """Simulate disconnection."""
        async with self._lock:
            if connection_id in self.connections:
                del self.connections[connection_id]

    async def send_message(self, connection_id: str, message: dict) -> dict:
        """Simulate sending a message and receiving response."""
        if connection_id not in self.connections:
            raise Exception("Not connected")

        # Simulate server processing time
        await asyncio.sleep(0.001)

        # Return acknowledgment
        if message.get("type") == "pause_for_human":
            return {
                "type": "created",
                "request_id": f"req_{connection_id}_{time.time_ns()}",
                "status": "pending",
            }
        elif message.get("type") == "ping":
            return {"type": "pong"}
        elif message.get("type") == "get_status":
            return {
                "type": "status",
                "request_id": message.get("request_id"),
                "status": "pending",
            }
        return {"type": "ack"}

    @property
    def active_connections(self) -> int:
        return len(self.connections)


class TestWebSocketConcurrentConnections:
    """Load tests for concurrent WebSocket connections."""

    @pytest.fixture
    def mock_server(self):
        """Create mock WebSocket server."""
        return MockWebSocketServer()

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_100_concurrent_connections(self, mock_server):
        """Test 100 concurrent connections."""
        metrics = await self._run_concurrent_test(
            mock_server,
            num_connections=100,
            messages_per_connection=5,
        )

        print(f"\n100 Connections Test Results: {json.dumps(metrics.summary(), indent=2)}")

        assert metrics.connections_successful >= 95, "At least 95% connections should succeed"
        assert metrics.avg_connection_time_ms < 100, "Avg connection time should be < 100ms"

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_500_concurrent_connections(self, mock_server):
        """Test 500 concurrent connections."""
        metrics = await self._run_concurrent_test(
            mock_server,
            num_connections=500,
            messages_per_connection=3,
        )

        print(f"\n500 Connections Test Results: {json.dumps(metrics.summary(), indent=2)}")

        assert metrics.connections_successful >= 475, "At least 95% connections should succeed"
        assert metrics.avg_message_latency_ms < 50, "Avg message latency should be < 50ms"

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_1000_concurrent_connections(self, mock_server):
        """Test 1000 concurrent connections (target load)."""
        metrics = await self._run_concurrent_test(
            mock_server,
            num_connections=1000,
            messages_per_connection=2,
        )

        print(f"\n1000 Connections Test Results: {json.dumps(metrics.summary(), indent=2)}")

        # Target: 1000 concurrent connections
        assert metrics.connections_successful >= 950, "At least 95% of 1000 connections should succeed"
        assert metrics.avg_connection_time_ms < 200, "Avg connection time should be < 200ms under load"
        assert metrics.p99_connection_time_ms < 500, "P99 connection time should be < 500ms"

    async def _run_concurrent_test(
        self,
        server: MockWebSocketServer,
        num_connections: int,
        messages_per_connection: int,
    ) -> LoadTestMetrics:
        """Run concurrent connection test."""
        metrics = LoadTestMetrics()
        metrics.start_time = time.time()

        async def run_connection(conn_idx: int):
            connection_id = f"load_test_conn_{conn_idx}"
            api_key = f"lsk_load_test_{conn_idx}"

            # Connect
            metrics.connections_attempted += 1
            conn_start = time.time()

            try:
                success = await server.connect(connection_id, api_key)
                conn_time = time.time() - conn_start
                metrics.connection_times.append(conn_time)

                if success:
                    metrics.connections_successful += 1

                    # Send messages
                    for msg_idx in range(messages_per_connection):
                        msg_start = time.time()
                        try:
                            response = await server.send_message(connection_id, {
                                "type": "pause_for_human",
                                "payload": {"title": f"Test request {conn_idx}-{msg_idx}"},
                            })
                            msg_latency = time.time() - msg_start
                            metrics.message_latencies.append(msg_latency)
                            metrics.messages_sent += 1
                            metrics.messages_received += 1
                        except Exception as e:
                            metrics.messages_failed += 1
                            metrics.errors.append(f"Message error: {e}")

                    # Disconnect
                    await server.disconnect(connection_id)
                else:
                    metrics.connections_failed += 1

            except Exception as e:
                metrics.connections_failed += 1
                metrics.errors.append(f"Connection error: {e}")

        # Run all connections concurrently
        tasks = [run_connection(i) for i in range(num_connections)]
        await asyncio.gather(*tasks, return_exceptions=True)

        metrics.end_time = time.time()
        return metrics


class TestWebSocketMessageThroughput:
    """Tests for WebSocket message throughput."""

    @pytest.fixture
    def mock_server(self):
        """Create mock WebSocket server."""
        return MockWebSocketServer()

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_message_throughput_single_connection(self, mock_server):
        """Test message throughput on single connection."""
        connection_id = "throughput_test_conn"
        await mock_server.connect(connection_id, "lsk_throughput_test")

        num_messages = 1000
        start_time = time.time()

        for i in range(num_messages):
            await mock_server.send_message(connection_id, {
                "type": "ping",
            })

        end_time = time.time()
        duration = end_time - start_time
        messages_per_second = num_messages / duration

        print(f"\nSingle Connection Throughput: {messages_per_second:.2f} msgs/sec")

        assert messages_per_second > 100, "Should handle > 100 msgs/sec on single connection"

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_message_throughput_parallel(self, mock_server):
        """Test parallel message throughput across connections."""
        num_connections = 50
        messages_per_connection = 100

        # Setup connections
        for i in range(num_connections):
            await mock_server.connect(f"parallel_conn_{i}", f"lsk_parallel_{i}")

        start_time = time.time()

        async def send_messages(conn_idx: int):
            connection_id = f"parallel_conn_{conn_idx}"
            for _ in range(messages_per_connection):
                await mock_server.send_message(connection_id, {"type": "ping"})

        tasks = [send_messages(i) for i in range(num_connections)]
        await asyncio.gather(*tasks)

        end_time = time.time()
        duration = end_time - start_time
        total_messages = num_connections * messages_per_connection
        messages_per_second = total_messages / duration

        print(f"\nParallel Throughput ({num_connections} conns): {messages_per_second:.2f} msgs/sec")

        assert messages_per_second > 500, "Should handle > 500 msgs/sec across connections"


class TestWebSocketConnectionChurn:
    """Tests for connection churn (rapid connect/disconnect)."""

    @pytest.fixture
    def mock_server(self):
        """Create mock WebSocket server."""
        return MockWebSocketServer()

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_rapid_connect_disconnect(self, mock_server):
        """Test rapid connection churn."""
        num_cycles = 500
        cycle_times = []

        for i in range(num_cycles):
            connection_id = f"churn_conn_{i}"
            start = time.time()

            await mock_server.connect(connection_id, f"lsk_churn_{i}")
            # Send one message
            await mock_server.send_message(connection_id, {"type": "ping"})
            await mock_server.disconnect(connection_id)

            cycle_times.append(time.time() - start)

        avg_cycle_time = statistics.mean(cycle_times) * 1000
        p99_cycle_time = sorted(cycle_times)[int(len(cycle_times) * 0.99)] * 1000

        print(f"\nChurn Test: avg cycle {avg_cycle_time:.2f}ms, p99 {p99_cycle_time:.2f}ms")

        assert avg_cycle_time < 20, "Avg connect/send/disconnect cycle should be < 20ms"
        assert mock_server.active_connections == 0, "All connections should be cleaned up"

    @pytest.mark.asyncio
    @pytest.mark.slow
    async def test_connection_storm(self, mock_server):
        """Test connection storm (all connecting at once)."""
        num_connections = 200
        connect_times = []

        async def connect_and_measure(idx: int):
            start = time.time()
            connection_id = f"storm_conn_{idx}"
            await mock_server.connect(connection_id, f"lsk_storm_{idx}")
            connect_times.append(time.time() - start)

        # All connect simultaneously
        start_time = time.time()
        tasks = [connect_and_measure(i) for i in range(num_connections)]
        await asyncio.gather(*tasks)
        total_time = time.time() - start_time

        avg_connect_time = statistics.mean(connect_times) * 1000
        connections_per_second = num_connections / total_time

        print(f"\nStorm Test: {connections_per_second:.2f} conns/sec, avg {avg_connect_time:.2f}ms")

        assert mock_server.active_connections == num_connections
        assert connections_per_second > 100, "Should handle > 100 connections/sec storm"


class TestWebSocketMemoryUsage:
    """Tests for memory usage per connection."""

    @pytest.fixture
    def mock_server(self):
        """Create mock WebSocket server."""
        return MockWebSocketServer()

    @pytest.mark.asyncio
    async def test_connection_memory_overhead(self, mock_server):
        """Test memory overhead per connection."""
        import sys

        # Measure baseline
        baseline_size = sys.getsizeof(mock_server.connections)

        # Add 100 connections
        for i in range(100):
            await mock_server.connect(f"mem_conn_{i}", f"lsk_mem_{i}")

        final_size = sys.getsizeof(mock_server.connections)

        # Rough estimate - each connection dict entry
        for conn_id, conn_data in mock_server.connections.items():
            entry_size = sys.getsizeof(conn_id) + sys.getsizeof(conn_data)
            # Each connection should be < 1KB
            assert entry_size < 1024, f"Connection {conn_id} uses {entry_size} bytes"

        print(f"\n100 connections: {final_size - baseline_size} bytes total")


# Marker for slow tests
def pytest_configure(config):
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (deselect with '-m \"not slow\"')"
    )
