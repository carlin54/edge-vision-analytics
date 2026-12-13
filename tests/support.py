"""Shared helpers for every SIT tier (integration, e2e, visual, a11y, perf).

The stack under test is started by docker-compose.test.yml with
EVA_TEST_MODE=1, which exposes /api/test/{reset,seed,ingest}.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import httpx

API_URL = os.environ.get("API_URL", "http://django:8000")
UI_URL = os.environ.get("UI_URL", "http://frontend:4173")
AMQP_URL = os.environ.get("AMQP_URL", "amqp://guest:guest@rabbitmq:5672/%2F")

# Every tier pins its data window to this instant so numbers and screenshots
# are reproducible.
PINNED_END = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
PINNED_ISO = "2026-12-12T12:00:00Z"
DEMO_SEED = 7

# Desktop is the primary target (a monitoring console); tablet is checked too.
DESKTOP = {"width": 1440, "height": 900}
TABLET = {"width": 834, "height": 1112}


def api() -> httpx.Client:
    return httpx.Client(base_url=API_URL, timeout=30)


def reset() -> None:
    with api() as c:
        r = c.delete("/api/test/reset")
        assert r.status_code == 200, r.text


def seed(hours: float = 168, end: datetime = PINNED_END, seed_value: int = DEMO_SEED) -> int:
    with api() as c:
        r = c.post("/api/test/seed", json={"end": end.isoformat(), "hours": hours, "seed": seed_value})
        assert r.status_code == 200, r.text
        return r.json()["inserted"]


def summary(**params) -> dict:
    with api() as c:
        r = c.get("/api/events/summary/", params={"until": PINNED_ISO, **params})
        r.raise_for_status()
        return r.json()


def publish_amqp(payloads: list[dict]) -> None:
    """Publish like an edge node: fanout exchange consumed by consume_events."""
    import pika

    conn = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    ch = conn.channel()
    ch.exchange_declare(exchange="deepstream.events", exchange_type="fanout", durable=True)
    for p in payloads:
        ch.basic_publish(exchange="deepstream.events", routing_key="", body=json.dumps(p))
    conn.close()


def wait_for(predicate, timeout: float = 15, interval: float = 0.25, message: str = "condition"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"Timed out after {timeout}s waiting for {message} (last={last!r})")


def overview_url(**params) -> str:
    q = {"until": PINNED_ISO, **params}
    return f"{UI_URL}/overview?" + "&".join(f"{k}={v}" for k, v in q.items() if v is not None)
