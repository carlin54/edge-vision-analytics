"""Aggregations behind the Overview dashboard.

Two ideas keep the numbers honest:

* An *event* is one row from the edge (enter, exit, line crossing...). One
  animal walking through a scene produces several events, so event counts are
  not object counts.
* An *object* is a distinct ``tracker_id``. Edge nodes must make tracker ids
  unique per camera; we count ``(camera_id, tracker_id)`` pairs. Events with no
  tracker id are counted as one object each (nothing better is known).

All times are UTC. Every function takes an explicit ``end`` so the dashboard
can pin a window (``?until=``) for reproducible screenshots and tests.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Dict, List, Optional

from django.db.models import Avg, Count
from django.db.models.functions import ExtractHour, TruncDay, TruncHour, TruncMinute
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Event

RANGES: Dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
BUCKETS = {
    "minute": (TruncMinute, timedelta(minutes=1)),
    "hour": (TruncHour, timedelta(hours=1)),
    "day": (TruncDay, timedelta(days=1)),
}


class WindowError(ValueError):
    pass


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    bucket: str
    range_key: str

    @property
    def step(self) -> timedelta:
        return BUCKETS[self.bucket][1]


def default_bucket(span: timedelta) -> str:
    if span <= timedelta(hours=6):
        return "minute"
    if span <= timedelta(days=3):
        return "hour"
    return "day"


def floor_to(dt: datetime, bucket: str) -> datetime:
    dt = dt.replace(second=0, microsecond=0)
    if bucket in ("hour", "day"):
        dt = dt.replace(minute=0)
    if bucket == "day":
        dt = dt.replace(hour=0)
    return dt


def parse_window(params, now: Optional[datetime] = None) -> Window:
    """Read ``range``, ``until`` and ``bucket`` query params."""
    range_key = params.get("range", "24h")
    if range_key not in RANGES:
        raise WindowError(f"range must be one of {sorted(RANGES)}")
    until = params.get("until")
    if until:
        end = parse_datetime(until)
        if end is None:
            raise WindowError("until must be an ISO-8601 datetime")
        if timezone.is_naive(end):
            end = timezone.make_aware(end, dt_timezone.utc)
    else:
        end = now or timezone.now()
    span = RANGES[range_key]
    bucket = params.get("bucket") or default_bucket(span)
    if bucket not in BUCKETS:
        raise WindowError(f"bucket must be one of {sorted(BUCKETS)}")
    return Window(start=end - span, end=end, bucket=bucket, range_key=range_key)


def _split(value: Optional[str]) -> List[str]:
    return [v for v in (value or "").split(",") if v]


def filtered_events(window: Window, params) -> "QuerySet[Event]":
    qs = Event.objects.filter(ts__gte=window.start, ts__lt=window.end)
    if cams := _split(params.get("camera_id")):
        qs = qs.filter(camera_id__in=cams)
    if classes := _split(params.get("cls")):
        qs = qs.filter(cls__in=classes)
    if types := _split(params.get("event_type")):
        qs = qs.filter(event_type__in=types)
    return qs


def count_objects(qs) -> int:
    tracked = qs.exclude(tracker_id="").values("camera_id", "tracker_id").distinct().count()
    untracked = qs.filter(tracker_id="").count()
    return tracked + untracked


def summary(window: Window, params) -> dict:
    qs = filtered_events(window, params)
    by_class = []
    for row in qs.values("cls").annotate(events=Count("id"), avg_score=Avg("score")).order_by("-events"):
        cls_qs = qs.filter(cls=row["cls"])
        by_class.append({
            "cls": row["cls"] or "unknown",
            "events": row["events"],
            "objects": count_objects(cls_qs),
            "avg_score": round(row["avg_score"], 3) if row["avg_score"] is not None else None,
        })
    by_class.sort(key=lambda r: (-r["objects"], r["cls"]))

    by_camera = []
    for row in qs.values("camera_id").annotate(events=Count("id")).order_by("camera_id"):
        cam_qs = qs.filter(camera_id=row["camera_id"])
        classes = {
            r["cls"] or "unknown": r["n"]
            for r in cam_qs.exclude(tracker_id="").values("cls").annotate(n=Count("tracker_id", distinct=True))
        }
        by_camera.append({"camera_id": row["camera_id"], "events": row["events"],
                          "objects": count_objects(cam_qs), "by_class": classes})
    by_camera.sort(key=lambda r: (-r["objects"], r["camera_id"]))

    hours = [0] * 24
    for row in (qs.exclude(tracker_id="").annotate(h=ExtractHour("ts"))
                .values("h").annotate(n=Count("tracker_id", distinct=True))):
        hours[row["h"]] = row["n"]
    peak = max(range(24), key=lambda h: hours[h]) if any(hours) else None

    return {
        "window": _window_json(window),
        "totals": {
            "events": qs.count(),
            "objects": count_objects(qs),
            "cameras": qs.values("camera_id").distinct().count(),
            "classes": qs.values("cls").distinct().count(),
        },
        "by_class": by_class,
        "by_camera": by_camera,
        "by_event_type": list(qs.values("event_type").annotate(events=Count("id")).order_by("-events")),
        "by_hour_of_day": hours,
        "peak_hour": peak,
    }


def bucket_starts(window: Window) -> List[datetime]:
    first = floor_to(window.start, window.bucket)
    out, t = [], first
    while t < window.end:
        out.append(t)
        t += window.step
    return out


def timeseries(window: Window, params) -> dict:
    """Objects per bucket per class, zero-filled so charts have no gaps."""
    qs = filtered_events(window, params).exclude(tracker_id="")
    trunc = BUCKETS[window.bucket][0]
    rows = (qs.annotate(t=trunc("ts")).values("t", "cls")
            .annotate(objects=Count("tracker_id", distinct=True), events=Count("id")))
    starts = bucket_starts(window)
    index = {t: i for i, t in enumerate(starts)}
    series: Dict[str, dict] = {}
    for r in rows:
        t = r["t"]
        if timezone.is_naive(t):
            t = timezone.make_aware(t, dt_timezone.utc)
        i = index.get(t)
        if i is None:
            continue
        s = series.setdefault(r["cls"] or "unknown",
                              {"objects": [0] * len(starts), "events": [0] * len(starts)})
        s["objects"][i] += r["objects"]
        s["events"][i] += r["events"]
    return {
        "window": _window_json(window),
        "buckets": [t.isoformat() for t in starts],
        "series": [{"cls": k, **v} for k, v in sorted(series.items())],
    }


def _window_json(w: Window) -> dict:
    return {"start": w.start.isoformat(), "end": w.end.isoformat(), "bucket": w.bucket, "range": w.range_key}


def alert_window_count(event: Event, condition: dict, now: datetime) -> int:
    """Events counting toward an alert rule's threshold.

    Matches the triggering event's type and camera, and the rule's class filter
    when it has one. (The original implementation ignored the class filter when
    counting, so a "3 dogs in 60s" rule fired on 3 events of any class.)
    """
    window_seconds = condition.get("window_seconds", 60)
    qs = Event.objects.filter(
        event_type=event.event_type,
        camera_id=condition.get("camera_id") or event.camera_id,
        ts__gte=now - timedelta(seconds=window_seconds),
    )
    if condition.get("class"):
        qs = qs.filter(cls=condition["class"])
    return qs.count()
