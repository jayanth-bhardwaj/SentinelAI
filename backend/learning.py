"""Versioned, owner-scoped models for time-ordered project measurements."""

import asyncio
import hashlib
import itertools
import json
import logging
import math
import time
from bisect import bisect_left
from collections import defaultdict
from secrets import token_hex
from statistics import median
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from . import alerts, analytics
from .database import ModelVersion, Observation, Project
from .metrics import FEATURES

MINIMUM = 40
REFRESH = 24
WINDOW = 160
VERSIONS = 3
LEASE_SECONDS = 300
log = logging.getLogger(__name__)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["train", "pause", "resume"]


def compile_model(pid, origin, metric, samples):
    """A 1D forest is a piecewise constant function. Persist inert JSON only."""
    center, scale, forest = analytics.fit(
        pid, origin, metric, tuple(p[2] for p in samples)
    )
    cuts = []
    scores = []
    if forest is not None:
        import numpy as np

        # sklearn trees compare float32 inputs against float64 thresholds.
        boundaries = sorted(
            {
                float(t)
                for tree in forest.estimators_
                for t, col in zip(tree.tree_.threshold, tree.tree_.feature, strict=True)
                if col >= 0
            }
        )
        for t in boundaries:
            v = np.float32(t)
            if float(v) > t:
                v = np.nextafter(v, np.float32(-np.inf))
            if not cuts or float(v) != cuts[-1]:
                cuts.append(float(v))
        probes = cuts + [
            float(np.nextafter(np.float32(cuts[-1]), np.float32(np.inf)))
            if cuts
            else 0.0
        ]
        scores = (-forest.score_samples([[x] for x in probes])).tolist()
    return {
        "center": center,
        "scale": scale,
        "cuts": cuts,
        "scores": scores,
        "training": len(samples),
        "from": samples[0][0],
        "through": samples[-1][0],
    }


def predict(artifact, value):
    delta = (value - artifact["center"]) / artifact["scale"]
    raw = None
    if artifact["scores"]:
        from struct import pack, unpack

        x = unpack("f", pack("f", delta))[0]
        raw = artifact["scores"][bisect_left(artifact["cuts"], x)]
    return raw, abs(delta)


def compare(artifact, holdout):
    flagged = {"median": 0, "forest": 0, "combined": 0}
    correct = {k: 0 for k in flagged}
    reviewed = 0
    for _, _, v, review in holdout:
        raw, distance = predict(artifact, v)
        forest, baseline = analytics.detectors(raw, distance)
        if review in ("confirmed", "expected"):
            reviewed += 1
        for name, guess in (
            ("median", baseline),
            ("forest", forest),
            ("combined", baseline or forest),
        ):
            flagged[name] += int(guess)
            if review in ("confirmed", "expected"):
                correct[name] += int(guess == (review == "confirmed"))
    return {
        "tested": len(holdout),
        "flagged": flagged,
        "correct": correct,
        "reviewed": reviewed,
        "forest_available": bool(artifact["scores"]),
        "fit_count": artifact["training"],
        "test_from": holdout[0][0],
        "test_through": holdout[-1][0],
    }


def diagnostics(metric, samples):
    """Describe a recent distribution shift and a conservative trend extrapolation."""
    result = {"shift": None, "forecast": None}
    if len(samples) >= 36:
        before = [p[2] for p in samples[-60:-12]]
        after = [p[2] for p in samples[-12:]]
        center = median(before)
        scale = max(
            analytics.FLOOR[metric],
            abs(center) * 0.02,
            1.4826 * median(abs(x - center) for x in before),
        )
        shift = (median(after) - center) / scale
        if abs(shift) >= 3:
            result["shift"] = {
                "before": center,
                "after": median(after),
                "distance": round(shift, 2),
            }
    if metric not in {"disk_pct", "memory_pct", "cpu_pct", "db_pct"}:
        return result
    window = samples[-60:]
    at = window[-1][0]
    span = at - window[0][0]
    if len({p[0] for p in window}) < 12 or span < 600:
        return result
    times = [p[0] - at for p in window]
    values = [p[2] for p in window]
    if max(b - a for a, b in itertools.pairwise(times)) > span / 3 or values[-1] >= 100:
        return result
    mx = sum(times) / len(times)
    my = sum(values) / len(values)
    xx = sum((x - mx) ** 2 for x in times)
    yy = sum((v - my) ** 2 for v in values)
    xy = sum((x - mx) * (v - my) for x, v in zip(times, values, strict=True))
    if xy <= 0 or yy == 0 or xy * xy < 0.80 * xx * yy:
        return result
    slope = xy / xx
    seconds = (100 - values[-1]) / slope
    if slope * span >= 2 and 0 < seconds <= min(7 * 86400, 3 * span):
        result["forecast"] = {
            "at": at + math.ceil(seconds),
            "as_of": at,
            "count": len(times),
            "r2": round(xy * xy / (xx * yy), 3),
            "span": span,
            "value": values[-1],
        }
    return result


def series(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.observed is not None:
            for k in FEATURES:
                if k in row.metrics:
                    groups[(row.origin, k)].append(
                        (
                            row.observed,
                            row.id,
                            row.metrics[k],
                            (row.reviews or {}).get(k),
                        )
                    )
    return {k: sorted(v) for k, v in groups.items()}


def versions(db, pid, *, metadata_only=False):
    result = defaultdict(list)
    query = (
        select(ModelVersion).filter_by(project_id=pid).order_by(ModelVersion.id.desc())
    )
    if metadata_only:
        query = query.options(defer(ModelVersion.artifact))
    for v in db.scalars(query):
        result[(v.origin, v.metric)].append(v)
    return result


def new_samples(samples, previous):
    # Backfills older than the validation window cannot change either fit.
    return sum(row[1] > previous.last_id for row in samples[-WINDOW:])


def fit_version(pid, origin, metric, samples, previous, manual):
    if len(samples) < MINIMUM:
        return None
    # Keep a chronological holdout and all tied timestamps together.
    window = samples[-WINDOW:]
    split = len(window) * 4 // 5
    while split and window[split - 1][0] == window[split][0]:
        split -= 1
    train = [p for p in window[:split] if p[3] != "confirmed"]
    if len(train) < analytics.MIN_HISTORY:
        return None
    reviews = [
        (i, label) for _, i, _, label in window if label in {"expected", "confirmed"}
    ]
    digest = hashlib.sha256(json.dumps(reviews).encode()).hexdigest()
    last_id = max(s[1] for s in samples)
    if previous and previous.report["feedback"] == digest:
        added = new_samples(window, previous)
        if added == 0 or (not manual and added < REFRESH):
            return None
    test_model = compile_model(pid, origin, metric, train)
    comparison = compare(test_model, window[split:])
    approved = [p for p in window if p[3] != "confirmed"][-128:]
    artifact = compile_model(pid, origin, metric, approved)
    report = {
        "schema": 1,
        "feedback": digest,
        "excluded": sum(p[3] == "confirmed" for p in window),
        "expected": sum(p[3] == "expected" for p in window),
        "validation": comparison,
        "training": len(approved),
        "through": window[-1][0],
        "from": approved[0][0],
        "method": "Isolation Forest + median"
        if artifact["scores"]
        else "Median · flat history",
    }
    return ModelVersion(
        project_id=pid,
        origin=origin,
        metric=metric,
        trained=int(time.time()),
        last_id=last_id,
        report=report,
        artifact=artifact,
    )


def train(db, p, manual=False):
    """Snapshot under the project lock, then fit without holding a connection."""
    pid = p.id
    now = int(time.time())
    if p.training_claim and p.training_due and p.training_due > now:
        raise HTTPException(409, "Training is already in progress.")
    rows = analytics.recent(db, pid)
    latest = rows[0].id if rows else 0
    samples_by_stream = series(rows)
    existing = versions(db, pid, metadata_only=True)
    claim = token_hex(16)
    p.training_claim = claim
    # A crashed worker leaves the job eligible for another attempt after expiry.
    p.training_due = now + LEASE_SECONDS
    db.flush()
    db.expunge_all()
    db.commit()

    candidates = []
    try:
        for (origin, metric), samples in samples_by_stream.items():
            prior = existing[(origin, metric)]
            version = fit_version(
                pid, origin, metric, samples, prior[0] if prior else None, manual
            )
            if version is not None:
                candidates.append((version, prior[VERSIONS - 1 :]))
    except Exception:
        # Preserve the retry deadline for automatic jobs without blocking a
        # manual retry. Never clear another worker's replacement claim.
        failed = db.scalar(
            select(Project).filter_by(id=pid, training_claim=claim).with_for_update()
        )
        if failed:
            failed.training_claim = None
            if not failed.auto_train:
                failed.training_due = None
            db.commit()
        raise

    # Pause, changed reviews, reduced retention or a newer job invalidate the fit.
    p = db.scalar(
        select(Project).filter_by(id=pid, training_claim=claim).with_for_update()
    )
    if not p:
        db.rollback()
        if manual:
            raise HTTPException(409, "Training was superseded. Refresh model history.")
        return 0
    for version, expired in candidates:
        db.add(version)
        for old in expired:
            db.delete(old)
    p.training_claim = None
    p.training_due = None
    if (
        p.auto_train
        and db.scalar(
            select(Observation.id)
            .where(Observation.project_id == pid, Observation.id > latest)
            .limit(1)
        )
        is not None
    ):
        p.queue_learning()
    if candidates:
        alerts.audit(db, p, f"Trained {len(candidates)} monitoring models")
    db.commit()
    return len(candidates)


def run_command(db, p, body):
    if body.action == "train":
        return {"saved": train(db, p, True)}
    p.training_claim = None
    p.auto_train = body.action == "resume"
    p.training_due = int(time.time()) + 60 if p.auto_train else None
    alerts.audit(
        db,
        p,
        "Enabled automatic training" if p.auto_train else "Paused automatic training",
    )
    db.commit()
    return {"auto": p.auto_train}


def due(engine):
    with Session(engine, expire_on_commit=False) as db:
        p = db.scalar(
            select(Project)
            .where(
                Project.auto_train.is_(True), Project.training_due <= int(time.time())
            )
            .order_by(Project.training_due, Project.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not p:
            return False
        train(db, p)
        return True


async def trainer(engine):
    while True:
        try:
            worked = await asyncio.to_thread(due, engine)
        except Exception:  # noqa: BLE001 - a failed training job must not terminate the worker
            log.error(
                "Scheduled training failed. Check database and model dependencies."
            )
            worked = False
        await asyncio.sleep(1 if worked else 15)


def describe(p, rows, saved):
    streams = []
    for (origin, metric), samples in sorted(series(rows).items()):
        history = saved.get((origin, metric), [])
        streams.append(
            {
                "origin": origin,
                "metric": metric,
                "count": len(samples),
                "versions": [
                    {
                        "id": v.id,
                        "trained": v.trained,
                        **{k: x for k, x in v.report.items() if k != "feedback"},
                    }
                    for v in history
                ],
                "new": new_samples(samples, history[0]) if history else len(samples),
                **diagnostics(metric, samples),
            }
        )
    return {
        "auto": p.auto_train,
        "due": p.training_due if not p.training_claim else None,
        "training": bool(
            p.training_claim and p.training_due and p.training_due > time.time()
        ),
        "minimum": MINIMUM,
        "refresh": REFRESH,
        "window": WINDOW,
        "streams": streams,
    }
