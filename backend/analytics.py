"""Time-ordered, per-source anomaly analysis of a project's recent observations."""

from collections import defaultdict
from functools import lru_cache
from statistics import median
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from . import alerts
from .database import Observation
from .metrics import FEATURES, Metric

MIN_HISTORY = 24
HISTORY = 128
BLOCK = 64
MODEL = "Isolation Forest + median absolute deviation · v1"
# Minimum scale in native units prevents measurement noise from triggering
# on a perfectly flat series. 2% also bounds sensitivity on large baselines.
FLOOR = {
    "latency_ms": 5,
    "cpu_pct": 1,
    "memory_pct": 1,
    "disk_pct": 1,
    "db_pct": 1,
    "net_rx_bytes_s": 1024,
    "net_tx_bytes_s": 1024,
    "value": 1e-8,
}


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    metric: Metric
    verdict: Literal["confirmed", "expected", "unreviewed"]


@lru_cache(maxsize=96)
def fit(project_id, source, metric, values):
    center = median(values)
    mad = median(abs(x - center) for x in values)
    scale = max(1.4826 * mad, abs(center) * 0.02, FLOOR[metric])
    model = None
    if min(values) != max(values):
        from sklearn.ensemble import IsolationForest

        model = IsolationForest(n_estimators=32, random_state=42, n_jobs=1)
        model.fit([[(x - center) / scale] for x in values])
    return center, scale, model


def detectors(raw, distance):
    """Use the same thresholds for scoring, validation and explanations."""
    return raw is not None and raw >= 0.60 and distance >= 3, distance >= 6


def score(project_id, source, metric, points, saved=()):
    """Points are sorted (epoch, reading ID, measurement). Never split ties."""
    from .learning import predict

    # A saved model can score even the first visible point. Only rolling fits
    # require 24 prior measurements in the current dashboard window.
    start = 0
    while start < len(points):
        end = min(len(points), MIN_HISTORY if start == 0 else start + BLOCK)
        while end < len(points) and points[end][0] == points[end - 1][0]:
            end += 1
        batch = points[start:end]
        versions = [
            next(
                (v for v in saved if v.last_id < rid and v.report["through"] < at), None
            )
            for at, rid, _ in batch
        ]
        # Fit a rolling baseline only for points without a usable version.
        fallback = [p for p, v in zip(batch, versions, strict=True) if v is None]
        if start and fallback:
            earlier = points[max(0, start - HISTORY) : start]
            center, scale, forest = fit(
                project_id, source, metric, tuple(x[2] for x in earlier)
            )
            deviations = [[(x - center) / scale] for _, _, x in fallback]
            scores = (
                -forest.score_samples(deviations) if forest else [None] * len(fallback)
            )
            rolling = iter(zip(scores, deviations, strict=True))
            baseline = {
                "center": center,
                "scale": scale,
                "training": len(earlier),
                "from": earlier[0][0],
                "through": earlier[-1][0],
            }
        for (at, rid, value), version in zip(batch, versions, strict=True):
            if version:
                artifact = version.artifact
                raw, distance = predict(artifact, value)
            elif not start:
                continue
            else:
                artifact = baseline
                raw, deviation = next(rolling)
                distance = abs(deviation[0])
            unusual, extreme = detectors(raw, distance)
            yield {
                "reading": rid,
                "at": at,
                "origin": source,
                "metric": metric,
                "value": value,
                "median": artifact["center"],
                "scale": artifact["scale"],
                "training": artifact["training"],
                "from": artifact["from"],
                "through": artifact["through"],
                "version": version.id if version else None,
                "score": round(float(raw), 4) if raw is not None else None,
                "baseline_flagged": extreme,
                "reason": "forest" if unusual else "baseline" if extreme else None,
            }
        start = end


def recent(db, pid):
    return list(
        db.scalars(
            select(Observation)
            .filter_by(project_id=pid)
            .order_by(Observation.id.desc())
            .limit(1000)
        )
    )


def analyze(pid, rows, saved=None):
    groups = defaultdict(list)
    undated = 0
    reviews = {}
    for row in rows:
        if row.observed is None:
            undated += 1
            continue
        reviews[row.id] = row.reviews or {}
        for field in FEATURES:
            if field in row.metrics:
                groups[(row.origin, field)].append(
                    (row.observed, row.id, row.metrics[field])
                )
    results = []
    series = []
    for (source, field), points in sorted(groups.items()):
        points.sort()
        last = None
        flagged = 0
        tested = 0
        for point in score(
            pid, source, field, points, (saved or {}).get((source, field), ())
        ):
            tested += 1
            last = point
            if point["reason"]:
                flagged += 1
                point["review"] = reviews[point["reading"]].get(field, "unreviewed")
                results.append(point)
        series.append(
            {
                "origin": source,
                "metric": field,
                "count": len(points),
                "tested": tested,
                "flagged": flagged,
                "latest": last,
            }
        )
    results.sort(key=lambda x: (x["at"], x["reading"]), reverse=True)
    return {
        "model": MODEL,
        "minimum": MIN_HISTORY,
        "readings": len(rows),
        "undated": undated,
        "series": series,
        "findings": results,
    }


def review(db, p, rid, body):
    from .learning import versions

    row = db.scalar(
        select(Observation).filter_by(project_id=p.id, id=rid).with_for_update()
    )
    if not row or body.metric not in row.metrics:
        raise HTTPException(404, "Reading or metric not found.")
    if not any(
        x["reading"] == rid and x["metric"] == body.metric
        for x in analyze(p.id, recent(db, p.id), versions(db, p.id))["findings"]
    ):
        raise HTTPException(
            409, "This finding is no longer in the current analysis. Refresh and retry."
        )
    row.reviews = {**(row.reviews or {}), body.metric: body.verdict}
    p.queue_learning(invalidate=True)
    alerts.audit(db, p, f"Reviewed {body.metric} on reading #{rid} · {body.verdict}")
    db.commit()
    return {"verdict": body.verdict}
