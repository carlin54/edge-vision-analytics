"""Event ingestion shared by the RabbitMQ consumer and the test API.

Keeping this out of the management command means the exact code path that
handles production traffic is the one unit tests and the SIT seed exercise.
"""
from __future__ import annotations

import logging
from datetime import datetime
from datetime import timezone as dt_timezone

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone

from .detection_analytics import alert_window_count
from .models import AlertRule, AlertTrigger, Event

logger = logging.getLogger(__name__)


def parse_ts(ts):
    if not ts:
        return timezone.now()
    if isinstance(ts, datetime):
        parsed = ts
    else:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else timezone.make_aware(parsed, dt_timezone.utc)


def event_from_payload(payload: dict) -> Event:
    """Build (unsaved) Event from the edge JSON schema. Accepts ``class`` or ``cls``."""
    return Event(
        device_id=payload.get("device_id", ""),
        camera_id=payload.get("camera_id", ""),
        event_type=payload.get("event_type", ""),
        cls=payload.get("class", payload.get("cls", "")),
        tracker_id=str(payload.get("tracker_id", "") or ""),
        score=payload.get("score"),
        speed_kmh=payload.get("speed_kmh"),
        direction=payload.get("direction", ""),
        ts=parse_ts(payload.get("ts")),
        zone_id=payload.get("zone_id", ""),
        line_id=payload.get("line_id", ""),
        config_version=payload.get("config_version", 0),
        bbox=payload.get("bbox", {}),
        attrs=payload.get("attrs", {}),
    )


def persist_event(payload: dict) -> Event:
    event = event_from_payload(payload)
    event.save()
    return event


def relay_event(payload: dict) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)("events", {"type": "event.message", "data": payload})


def evaluate_alerts(event: Event) -> list:
    """Fire every enabled rule whose filters match and whose threshold is met."""
    fired = []
    layer = get_channel_layer()
    for rule in AlertRule.objects.filter(enabled=True, event_type=event.event_type):
        condition = rule.condition or {}
        if condition.get("camera_id") and condition["camera_id"] != event.camera_id:
            continue
        if condition.get("class") and condition["class"] != event.cls:
            continue
        threshold = condition.get("threshold_count", 1)
        window_seconds = condition.get("window_seconds", 60)
        count = alert_window_count(event, condition, timezone.now())
        if count < threshold:
            logger.debug("Rule %s not met: %s < %s", rule.id, count, threshold)
            continue
        AlertTrigger.objects.create(alert_rule=rule, event=event,
                                    context={"count": count, "window_seconds": window_seconds})
        rule.last_triggered = timezone.now()
        rule.save(update_fields=["last_triggered"])
        fired.append(rule)
        if layer is not None:
            async_to_sync(layer.group_send)("alerts", {"type": "alert.triggered", "data": {
                "rule_id": rule.id, "rule_name": rule.name, "event_id": event.id, "count": count,
                "event_type": event.event_type, "camera_id": event.camera_id, "class": event.cls,
                "triggered_at": timezone.now().isoformat(),
            }})
    return fired
