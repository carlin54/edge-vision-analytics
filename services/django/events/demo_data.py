"""Deterministic synthetic detection events for demos, screenshots and tests.

This is *not* model output. It exists so the dashboard can be shown and tested
without a camera or GPU. Each simulated object produces an ``object_entered``
and an ``object_exited`` event (and a ``line_crossing`` for cars on the street
camera), matching what ``edge/`` emits for real video.

Activity follows simple time-of-day profiles (cars at rush hour, rabbits at
dawn and dusk, cats at night, dogs on walk times) so the charts have shape.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from typing import Dict, Iterator, List

DEMO_DEVICE = "demo-edge-1"

# camera -> {class: peak objects per hour}
CAMERAS: Dict[str, Dict[str, float]] = {
    "driveway": {"car": 6.0, "cat": 1.5},
    "backyard": {"dog": 4.0, "cat": 2.0, "rabbit": 2.5},
    "street": {"car": 14.0, "dog": 2.0},
    "garden": {"rabbit": 4.0, "cat": 1.5},
}

# Hours of peak activity per class (UTC, treated as local for the demo).
PEAKS: Dict[str, List[float]] = {
    "car": [8.0, 17.5],
    "dog": [7.0, 18.5],
    "cat": [22.0, 4.0],
    "rabbit": [6.0, 20.0],
}
DWELL_S = {"car": (3, 25), "dog": (8, 120), "cat": (10, 300), "rabbit": (15, 400)}


def activity(cls: str, hour: float) -> float:
    """0..1 intensity: sum of circular Gaussian bumps around the class's peaks."""
    total = 0.0
    for peak in PEAKS[cls]:
        d = min(abs(hour - peak), 24 - abs(hour - peak))
        total += math.exp(-(d ** 2) / (2 * 1.5 ** 2))
    return min(1.0, 0.08 + total)


def generate(end: datetime, hours: float = 24, seed: int = 7) -> Iterator[dict]:
    """Yield event payloads (edge JSON schema) for ``hours`` before ``end``."""
    rng = random.Random(seed)
    start = end - timedelta(hours=hours)
    track = 0
    for camera, rates in CAMERAS.items():
        for cls, peak_rate in rates.items():
            t = start
            # Thinning of a non-homogeneous Poisson process.
            while True:
                t += timedelta(hours=rng.expovariate(peak_rate))
                if t >= end:
                    break
                hour = t.hour + t.minute / 60
                if rng.random() > activity(cls, hour):
                    continue
                track += 1
                tracker_id = f"{camera}-{track}"
                score = round(rng.uniform(0.45, 0.95), 3)
                x, y = rng.uniform(0.05, 0.7), rng.uniform(0.2, 0.7)
                w, h = rng.uniform(0.08, 0.25), rng.uniform(0.08, 0.25)
                bbox = {"x": round(x, 3), "y": round(y, 3), "w": round(w, 3), "h": round(h, 3)}
                lo, hi = DWELL_S[cls]
                dwell = rng.uniform(lo, hi)
                base = {"device_id": DEMO_DEVICE, "camera_id": camera, "class": cls,
                        "tracker_id": tracker_id, "score": score, "bbox": bbox}
                yield {**base, "event_type": "object_entered", "ts": t.isoformat()}
                if cls == "car" and camera == "street":
                    yield {**base, "event_type": "line_crossing", "line_id": "kerb",
                           "direction": rng.choice(["in", "out"]),
                           "ts": (t + timedelta(seconds=dwell / 2)).isoformat()}
                exit_ts = t + timedelta(seconds=dwell)
                if exit_ts < end:
                    yield {**base, "event_type": "object_exited", "ts": exit_ts.isoformat(),
                           "attrs": {"dwell_s": round(dwell, 1)}}
