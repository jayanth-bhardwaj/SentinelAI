"""Numeric project measurements shared by rules, analytics and Copilot."""

from typing import Literal, get_args

Metric = Literal[
    "latency_ms",
    "cpu_pct",
    "memory_pct",
    "disk_pct",
    "db_pct",
    "net_rx_bytes_s",
    "net_tx_bytes_s",
    "value",
]
FEATURES = get_args(Metric)
