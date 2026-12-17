"""Pure synthetic measurements. No system probes or network requests."""

from math import sin
from random import Random
from typing import Literal

from pydantic import BaseModel, ConfigDict

SERVICES = {
    "API Gateway": (480, 72, 39, 51),
    "Payment API": (198, 156, 43, 61),
    "Auth Service": (252, 86, 31, 41),
    "Order Service": (172, 125, 32, 48),
    "User Service": (114, 94, 21, 36),
    "Database": (346, 54, 48, 63),
}


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: Literal[
        "API Gateway",
        "Payment API",
        "Auth Service",
        "Order Service",
        "User Service",
        "Database",
    ]
    scenario: Literal[
        "High API traffic",
        "CPU overload",
        "Memory pressure",
        "Database slowdown",
        "Service outage",
        "API errors",
    ]


def sample(service, at, scenario=None):
    rps, latency, cpu, memory = SERVICES[service]
    t = at // 5
    rng = Random(f"{service}:{t}")
    load = 1 + 0.10 * sin(t / 8) + 0.06 * sin(t / 3) + rng.uniform(-0.19, 0.19)
    rps = round(rps * load)
    latency = round(latency * (load + rng.uniform(-0.14, 0.17)))
    cpu = round(cpu * load)
    memory += rng.randint(-5, 5)
    error = round(rng.uniform(0.01, 0.36), 2)
    match scenario:
        case "High API traffic":
            rps, latency, cpu, error = rps * 6, latency * 12, 92, 8.6
        case "CPU overload":
            cpu, latency = 98, latency * 7
        case "Memory pressure":
            memory, latency = 97, latency * 5
        case "Database slowdown":
            latency = 2150
        case "Service outage":
            rps, latency, cpu, memory, error = 0, None, 0, 0, 100
        case "API errors":
            error = 24.5
    status = (
        "Offline"
        if latency is None
        else "Degraded"
        if cpu >= 90 or memory >= 90 or latency >= 500 or error >= 5
        else "Healthy"
    )
    return {
        "service": service,
        "rps": rps,
        "latency": latency,
        "cpu": cpu,
        "memory": memory,
        "error": error,
        "status": status,
    }


def snapshot(at, runs, minutes):
    # Reconstruct a bounded timeline, including the current reading.
    series = []
    # Anchor interior samples to UTC buckets so a poll does not redraw history.
    window = minutes * 60
    bucket = (at * 90 - 1) // window
    moments = [at - window]
    moments.extend((bucket - i) * window // 90 for i in range(88, -1, -1))
    moments.append(at)
    for moment in moments:
        run = next(
            (
                r
                for r in runs
                if r.started <= moment and (r.stopped is None or moment < r.stopped)
            ),
            None,
        )
        rows = [
            sample(s, moment, run.scenario if run and run.service == s else None)
            for s in SERVICES
        ]
        requests = sum(r["rps"] for r in rows)
        latency = round(sum((r["latency"] or 0) * r["rps"] for r in rows) / requests)
        cpu = round(sum(r["cpu"] for r in rows) / len(rows))
        # Offline probes have no completed requests and are tracked separately.
        error = round(sum(r["error"] * r["rps"] for r in rows) / requests, 2)
        rng = Random(moment // 5)
        series.append(
            {
                "at": moment,
                "rps": requests,
                "latency": latency,
                "cpu": cpu,
                "error": error,
                "inbound": round(
                    requests
                    * (0.042 + 0.007 * sin(moment / 42) + rng.uniform(-0.008, 0.008)),
                    1,
                ),
                "outbound": round(
                    requests
                    * (0.023 + 0.004 * sin(moment / 56) + rng.uniform(-0.004, 0.004)),
                    1,
                ),
            }
        )
    return {"at": at, "services": rows, "series": series}
