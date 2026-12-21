"""Deterministic labelled benchmark. Evaluation fixtures never enter a user project."""

import json
import math
import random

from .analytics import MODEL, score


def evaluate():
    rng = random.Random(53)
    rows = []
    labels = set()
    for idx in range(800):
        latency = 120 + 10 * math.sin(idx / 20) + rng.gauss(0, 6)
        if idx in (133, 291, 420, 621):
            latency += 44
        if idx >= 32 and idx % 29 == 4:
            labels.add(idx)
            latency += rng.choice((25, 35, 60, 95, -55))
        rows.append((1710000000 + idx * 60, idx, latency))
    scores = list(score(0, "evaluation", "latency_ms", rows))

    def metrics(predictions):
        hits = len(predictions & labels)
        return {
            "true_positives": hits,
            "false_positives": len(predictions - labels),
            "missed": len(labels - predictions),
            "precision": round(hits / max(1, len(predictions)), 3),
            "recall": round(hits / len(labels), 3),
        }

    hybrid = {p["reading"] for p in scores if p["reason"]}
    robust = {
        p["reading"] for p in scores if abs(p["value"] - p["median"]) >= 6 * p["scale"]
    }
    return {
        "model": MODEL,
        "scored": len(scores),
        "labelled_spikes": len(labels),
        "baseline": metrics(robust),
        "forest": metrics({p["reading"] for p in scores if p["reason"] == "forest"}),
        "combined": metrics(hybrid),
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
