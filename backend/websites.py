"""Bounded, read-only HTTPS checks for registered project owners."""

import asyncio
import http.client
import ipaddress
import logging
import os
import re
import socket
import ssl
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import observability, runtime
from .database import Project, engine

PERIOD = 60
TIMEOUT = 6
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
logger = logging.getLogger(__name__)


class UnsafeAddress(ValueError):
    pass


def normalize(url):
    url = url.strip()
    if (
        not url
        or not url.isascii()
        or any(ord(c) < 33 or ord(c) > 126 or c in "?#@\\" for c in url)
    ):
        raise UnsafeAddress
    try:
        parts = urlsplit(url if "://" in url else "https://" + url)
        host = parts.hostname or ""
    except ValueError:
        raise UnsafeAddress from None
    if (
        parts.scheme != "https"
        or len(host) > 253
        or not HOST.fullmatch(host)
        or parts.netloc.lower() not in {host, host + ":443"}
        or host.endswith(
            (
                ".local",
                ".localdomain",
                ".localhost",
                ".internal",
                ".home",
                ".lan",
                ".onion",
                ".arpa",
                ".test",
                ".invalid",
            )
        )
        or parts.path.startswith("//")
    ):
        raise UnsafeAddress
    result = "https://" + host + (parts.path or "/")
    if len(result) > 512:
        raise UnsafeAddress
    return result


def public_ip(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise socket.gaierror
    for item in addresses:
        ip = ipaddress.ip_address(item[4][0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or (
                ip.version == 6
                and (
                    ip.ipv4_mapped
                    or ip.sixtofour
                    or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96")
                )
            )
        ):
            raise UnsafeAddress
    return addresses[0][4][0]


def fetch_status(url):
    parts = urlsplit(normalize(url))
    host = parts.hostname
    address = public_ip(host)
    proxy = getproxies().get("https")
    context = ssl.create_default_context()
    if proxy and not proxy_bypass(host):
        # The deployment's trusted egress proxy resolves the CONNECT destination.
        # It must enforce public-only DNS and have no upstream credential injection.
        info = urlsplit(proxy)
        if info.scheme != "http" or not info.hostname or info.username is not None:
            raise OSError("Unsupported egress configuration")
        conn = http.client.HTTPSConnection(
            info.hostname, info.port or 80, timeout=TIMEOUT, context=context
        )
        conn.set_tunnel(host, 443)
    else:
        # Pin the validated address while retaining the original host for SNI and TLS.
        conn = http.client.HTTPSConnection(host, 443, timeout=TIMEOUT, context=context)
        conn._create_connection = lambda *args, **kwargs: socket.create_connection(
            (address, 443), TIMEOUT
        )
    try:
        conn.request(
            "GET",
            parts.path,
            headers={
                "Host": host,
                "User-Agent": "SentinelAI-Availability/1.0",
                "Connection": "close",
                "Accept": "*/*",
            },
        )
        with conn.getresponse() as response:
            return response.status
    finally:
        conn.close()


def measure(url):
    started = time.monotonic()
    try:
        status = fetch_status(url)
    except UnsafeAddress:
        reason = "address"
    except socket.gaierror:
        reason = "dns"
    except ssl.SSLError:
        reason = "tls"
    except TimeoutError:
        reason = "timeout"
    except (OSError, http.client.HTTPException):
        reason = "connection"
    else:
        return {
            "status": status,
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }
    return {"level": "error", "reason": reason}


def verify(url):
    try:
        url = normalize(url)
    except UnsafeAddress:
        raise HTTPException(
            422,
            "Enter a public HTTPS hostname or path without credentials, query parameters, fragments or custom ports.",
        ) from None
    metrics = measure(url)
    if "reason" in metrics:
        detail = {
            "address": "Only public HTTPS destinations are allowed.",
            "dns": "Could not resolve this domain. Check the hostname.",
            "tls": "TLS verification failed. Check the certificate and hostname.",
            "timeout": "The site did not respond in time. Try again or use a lighter health endpoint.",
            "connection": "Could not reach this HTTPS endpoint from the monitoring server.",
        }
        raise HTTPException(422, detail[metrics["reason"]])
    return url, metrics


def store_check(db, p, metrics, at):
    from secrets import token_hex

    from .alerts import evaluate
    from .database import Observation
    from .projects import trim

    reading = Observation(
        project_id=p.id,
        event_key=token_hex(32),
        observed=at,
        received=at,
        origin="website",
        metrics=metrics,
    )
    db.add(reading)
    db.flush()
    evaluate(db, p, reading)
    trim(db, p)
    p.queue_learning()


def period(p):
    return (p.ops or {}).get("interval", PERIOD)


def record_due(db_engine):
    """Claim a scheduled slot before doing network I/O, then recheck the claim."""
    now = int(time.time())
    with Session(db_engine) as db:
        target = db.execute(
            select(Project.id, Project.website, Project.next_check, Project.ops)
            .where(Project.next_check <= now, Project.website.is_not(None))
            .order_by(Project.next_check, Project.id)
            .limit(1)
        ).first()
        if not target:
            return False
        claim = now + period(target)
        result = db.execute(
            update(Project)
            .where(
                Project.id == target.id,
                Project.next_check == target.next_check,
                Project.website == target.website,
            )
            .values(next_check=claim)
        )
        db.commit()
        if result.rowcount != 1:
            return False
    metrics = measure(target.website)
    with Session(db_engine) as db:
        p = db.scalar(
            select(Project)
            .where(
                Project.id == target.id,
                Project.website == target.website,
                Project.next_check == claim,
            )
            .with_for_update()
        )
        if p:
            store_check(db, p, metrics, int(time.time()))
            db.commit()
    return True


async def worker():
    while True:
        try:
            worked = await asyncio.to_thread(record_due, engine)
        except Exception:  # noqa: BLE001 - keep the worker alive after a failed check
            logger.error(
                "Website check failed. Verify database and worker configuration."
            )
            worked = False
        await asyncio.sleep(0.1 if worked else 3)


async def supervise(name, start, *args):
    """Recover one failed loop without cancelling its siblings. Propagate shutdown."""
    while True:
        try:
            await start(*args)
            logger.error("Worker %s returned unexpectedly. Restarting.", name)
        except Exception as exc:  # noqa: BLE001 - do not log targets or credentials
            logger.error(
                "Worker %s stopped (%s). Restarting.", name, type(exc).__name__
            )
        observability.event("worker_restart", loop=name)
        await asyncio.sleep(5)


async def run_workers():
    from . import delivery, reports
    from .learning import trainer
    from .maintenance import cleanup, retention

    tasks = [asyncio.create_task(supervise("website", worker)) for _ in range(3)]
    if runtime.PRODUCTION:
        tasks.append(asyncio.create_task(supervise("heartbeat", runtime.heartbeat)))
    elif os.getenv("SENTINEL_WORKERS") != "external":
        tasks.append(asyncio.create_task(supervise("heartbeat", local_heartbeat)))
    tasks.append(asyncio.create_task(supervise("trainer", trainer, engine)))
    tasks.append(asyncio.create_task(supervise("retention", retention, engine)))
    tasks.append(asyncio.create_task(supervise("cleanup", cleanup, engine)))
    tasks.append(asyncio.create_task(supervise("reports", reports.worker, engine)))
    tasks.append(asyncio.create_task(supervise("delivery.run", delivery.run, engine)))
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def local_heartbeat():
    while True:
        observability.embedded_beat = int(time.time())
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(app):
    runtime.startup()
    with observability.tracing():
        if os.getenv("SENTINEL_WORKERS") == "external":
            yield
            return
        task = asyncio.create_task(run_workers())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            observability.embedded_beat = None
