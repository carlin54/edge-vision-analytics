"""Small IoU tracker and the event state machine on top of it.

Deliberately simple (greedy IoU matching per class, like SORT without the
Kalman filter): it is enough to turn per-frame detections into one
``object_entered`` / ``object_exited`` pair per animal or car, which is what
the analytics count. DeepStream's NvDCF tracker plays this role on GPU nodes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .detector import Detection, iou

Point = Tuple[float, float]


@dataclass
class Track:
    track_id: int
    cls: str
    box: Tuple[float, float, float, float]
    score: float
    first_ts: float
    last_ts: float
    hits: int = 1
    missed: int = 0
    confirmed: bool = False
    best_score: float = 0.0
    side: Optional[int] = None  # which side of the counting line the centre is on

    @property
    def center(self) -> Point:
        x1, y1, x2, y2 = self.box
        return ((x1 + x2) / 2, (y1 + y2) / 2)


def line_side(p: Point, a: Point, b: Point) -> int:
    """+1 / -1 for the side of line a→b that point p is on (0 when on it)."""
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return 0 if abs(cross) < 1e-9 else (1 if cross > 0 else -1)


@dataclass
class TrackerConfig:
    iou_threshold: float = 0.3
    min_hits: int = 3  # frames before a track counts (suppresses one-frame false positives)
    max_missed: int = 15  # frames a track may vanish before it is closed
    line: Optional[Tuple[Point, Point]] = None
    line_id: str = "line-1"


@dataclass
class IouTracker:
    config: TrackerConfig = field(default_factory=TrackerConfig)
    tracks: Dict[int, Track] = field(default_factory=dict)
    next_id: int = 1

    def update(self, detections: Sequence[Detection], ts: float) -> List[Tuple[str, Track, dict]]:
        """Advance one frame. Returns (event_type, track, extra) tuples."""
        events: List[Tuple[str, Track, dict]] = []
        unmatched = list(range(len(detections)))
        for track in sorted(self.tracks.values(), key=lambda t: -t.score):
            cands = [i for i in unmatched if detections[i].cls == track.cls]
            if not cands:
                track.missed += 1
                continue
            ious = iou(np.array(track.box), np.array([detections[i].box for i in cands]))
            k = int(ious.argmax())
            if ious[k] < self.config.iou_threshold:
                track.missed += 1
                continue
            det = detections[cands[k]]
            unmatched.remove(cands[k])
            track.box, track.score, track.last_ts = det.box, det.score, ts
            track.hits += 1
            track.missed = 0
            track.best_score = max(track.best_score, det.score)
            events.extend(self._after_move(track))

        for i in unmatched:
            d = detections[i]
            t = Track(self.next_id, d.cls, d.box, d.score, ts, ts, best_score=d.score)
            self.next_id += 1
            self.tracks[t.track_id] = t
            events.extend(self._after_move(t))

        for tid in [tid for tid, t in self.tracks.items() if t.missed > self.config.max_missed]:
            t = self.tracks.pop(tid)
            if t.confirmed:
                events.append(("object_exited", t, {"dwell_s": round(t.last_ts - t.first_ts, 2)}))
        return events

    def flush(self) -> List[Tuple[str, Track, dict]]:
        """Close every open track (end of a video file)."""
        out = [("object_exited", t, {"dwell_s": round(t.last_ts - t.first_ts, 2)})
               for t in self.tracks.values() if t.confirmed]
        self.tracks.clear()
        return out

    def _after_move(self, t: Track) -> List[Tuple[str, Track, dict]]:
        events: List[Tuple[str, Track, dict]] = []
        if not t.confirmed and t.hits >= self.config.min_hits:
            t.confirmed = True
            events.append(("object_entered", t, {}))
        if self.config.line:
            side = line_side(t.center, *self.config.line)
            if side and t.side and side != t.side and t.confirmed:
                events.append(("line_crossing", t, {"line_id": self.config.line_id,
                                                    "direction": "in" if side > 0 else "out"}))
            if side:
                t.side = side
        return events
