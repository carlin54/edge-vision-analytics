"""Edge event JSON (same schema the DeepStream node publishes)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Tuple

from .tracker import Track


def to_payload(event_type: str, track: Track, extra: dict, *, camera_id: str, device_id: str,
               frame_shape: Tuple[int, int], model: str = "", run_id: str = "") -> dict:
    h, w = frame_shape
    x1, y1, x2, y2 = track.box
    payload = {
        "device_id": device_id,
        "camera_id": camera_id,
        "event_type": event_type,
        "class": track.cls,
        # Unique per camera *and* run so restarts never merge distinct animals.
        "tracker_id": f"{camera_id}-{run_id}-{track.track_id}" if run_id else f"{camera_id}-{track.track_id}",
        "score": round(track.best_score, 3),
        "ts": datetime.fromtimestamp(track.last_ts if event_type != "object_entered" else track.first_ts,
                                     tz=timezone.utc).isoformat(),
        "bbox": {"x": round(x1 / w, 4), "y": round(y1 / h, 4), "w": round((x2 - x1) / w, 4),
                 "h": round((y2 - y1) / h, 4)},
        "attrs": {"model": model} if model else {},
    }
    if "dwell_s" in extra:
        payload["attrs"]["dwell_s"] = extra["dwell_s"]
    if "line_id" in extra:
        payload["line_id"] = extra["line_id"]
        payload["direction"] = extra["direction"]
    return payload
