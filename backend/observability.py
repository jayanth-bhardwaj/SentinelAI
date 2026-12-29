"""Infrastructure measurements. Keep account and project data out of telemetry."""

import json
import logging
import os
import secrets
import shutil
import time
from contextlib import contextmanager
from threading import Lock
from urllib.parse import urlsplit

import psutil
from fastapi import HTTPException
from opentelemetry import trace
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from . import runtime
from .database import MAX_OVERFLOW, POOL_SIZE, ROOT, WorkerHeartbeat
from .private_settings import secret

registry = CollectorRegistry()
calls = Counter(
    "sentinel_http_requests", "API responses", ["group", "status"], registry=registry
)
duration = Histogram(
    "sentinel_http_duration_seconds",
    "Time to response headers",
    ["group"],
    registry=registry,
)
log = logging.getLogger("uvicorn.error")
tracer = trace.get_tracer("sentinel.api")
started = time.monotonic()
lock = Lock()
last_sample = None
cpu = None
embedded_beat = None


def event(kind, **fields):
    if os.getenv("SENTINEL_JSON_LOGS") == "1":
        log.info(
            json.dumps(
                {"event": kind, "at": int(time.time()), **fields}, separators=(",", ":")
            )
        )


@contextmanager
def tracing():
    """Opt-in bounded export. Never collect request bodies, headers or exceptions."""
    global tracer
    target = os.getenv("SENTINEL_TRACE_ENDPOINT")
    if not target:
        yield
        return
    parsed = urlsplit(target)
    local = parsed.scheme == "http" and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    if (
        (parsed.scheme != "https" and not local)
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Use an HTTPS trace endpoint or a loopback collector.")
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import TraceIdRatioBased

    provider = TracerProvider(
        resource=Resource(
            {"service.name": "sentinel-api", "service.version": runtime.VERSION}
        ),
        sampler=TraceIdRatioBased(0.1),
        shutdown_on_exit=False,
    )
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint=target, timeout=3),
            max_queue_size=512,
            max_export_batch_size=64,
        )
    )
    previous, tracer = tracer, provider.get_tracer("sentinel.api")
    try:
        yield
    finally:
        tracer = previous
        provider.shutdown()


async def observe(request, call_next):
    path = request.url.path
    if not path.startswith(("/api/", "/v1/")):
        return await call_next(request)
    if path == "/api/ingest" or path.startswith("/v1/"):
        group = "ingest"
    elif path in {"/api/health", "/api/ready", "/api/version"}:
        group = "health"
    else:
        group = "api"
    start = time.perf_counter()
    status = 500
    with tracer.start_as_current_span(
        "sentinel." + group,
        kind=trace.SpanKind.SERVER,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - start
            calls.labels(group, f"{status // 100}xx").inc()
            duration.labels(group).observe(elapsed)
            span.set_attribute("http.response.status_code", status)
            if status >= 500:
                span.set_status(trace.StatusCode.ERROR)
            event(
                "http", group=group, status=status, elapsed_ms=round(elapsed * 1000, 1)
            )


def process_stats():
    """CPU percent of one logical core, over successive samples."""
    global last_sample, cpu
    with lock:
        process = psutil.Process()
        times = process.cpu_times()
        now = time.monotonic()
        seconds = times.user + times.system
        if last_sample is None:
            last_sample = (now, seconds)
        elif now - last_sample[0] >= 1:
            cpu = round(
                max(0, seconds - last_sample[1]) * 100 / (now - last_sample[0]), 1
            )
            last_sample = (now, seconds)
        return cpu, process.memory_info().rss, seconds


def resources(db, now):
    pool = db.get_bind().pool
    start = time.perf_counter()
    db.execute(text("SELECT 1"))
    latency = (time.perf_counter() - start) * 1000
    try:
        percent, rss, seconds = process_stats()
    except (OSError, psutil.Error):
        percent = rss = seconds = None
    try:
        disk = shutil.disk_usage(ROOT)
    except OSError:
        disk = None

    worker = "Unverified"
    age = None
    if runtime.PRODUCTION:
        if not runtime.current(db):
            worker = "Schema mismatch"
        else:
            row = db.get(WorkerHeartbeat, 1)
            if row:
                age = now - row.last_seen
            worker = "Healthy" if runtime.worker_ready(db, now) else "Unavailable"
    elif os.getenv("SENTINEL_WORKERS") != "external" and embedded_beat is not None:
        age = now - embedded_beat
        worker = "Embedded" if 0 <= age <= 60 else "Unavailable"
    return {
        "worker": worker,
        "heartbeat_age": age,
        "uptime": int(time.monotonic() - started),
        "cpu_pct": percent,
        "cpu_seconds": seconds,
        "rss_bytes": rss,
        "disk_available": disk.free if disk else None,
        "disk_total": disk.total if disk else None,
        "db_latency_ms": round(latency, 2),
        "pool_used": pool.checkedout() if isinstance(pool, QueuePool) else None,
        "pool_limit": POOL_SIZE + MAX_OVERFLOW
        if db.get_bind().dialect.name in {"mysql", "mariadb"}
        else None,
    }


def authorize(header):
    try:
        token = (
            secret("SENTINEL_METRICS_TOKEN")
            if os.getenv("SENTINEL_METRICS_TOKEN_FILE")
            else None
        )
    except RuntimeError:
        token = None
    if (
        not token
        or len(token) < 32
        or not secrets.compare_digest(
            (header or "").encode(), ("Bearer " + token).encode()
        )
    ):
        raise HTTPException(404, "Not found")


def exposition(snapshot):
    # Per-scrape registry prevents stale values and mixing concurrent snapshots.
    current = CollectorRegistry()
    r = snapshot["resources"]
    for name, value in {
        "process_cpu_seconds": r["cpu_seconds"],
        "process_resident_memory_bytes": r["rss_bytes"],
        "disk_available_bytes": r["disk_available"],
        "disk_total_bytes": r["disk_total"],
        "db_pool_checked_out": r["pool_used"],
        "db_pool_limit": r["pool_limit"],
        "db_probe_seconds": r["db_latency_ms"] / 1000,
        "worker_heartbeat_age_seconds": r["heartbeat_age"],
        "worker_healthy": int(r["worker"] in {"Healthy", "Embedded"}),
        "jobs_overdue": int(snapshot["overdue"]),
        "failed_deliveries": snapshot["failed_deliveries"],
        "failed_schedules": snapshot["failed_schedules"],
        "backup_recent": int(snapshot["backup"]["state"] == "Recent"),
    }.items():
        if value is not None:
            Gauge("sentinel_" + name, name.replace("_", " "), registry=current).set(
                value
            )
    if snapshot["offsite"]["state"] != "Unconfigured":
        Gauge(
            "sentinel_offsite_recent",
            "Remote archive verified in the last 26 hours",
            registry=current,
        ).set(int(snapshot["offsite"]["state"] == "Recent"))
    jobs = Gauge(
        "sentinel_jobs_due", "Currently due by queue", ["queue"], registry=current
    )
    lag = Gauge(
        "sentinel_job_lag_seconds", "Oldest due item", ["queue"], registry=current
    )
    for name, job in snapshot["jobs"].items():
        jobs.labels(name).set(job["due"])
        lag.labels(name).set(
            snapshot["checked"] - job["oldest"] if job["oldest"] is not None else 0
        )
    return generate_latest(registry) + generate_latest(current)
