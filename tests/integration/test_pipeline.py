"""Edge → RabbitMQ → consume_events worker → Postgres → API, and the alert path."""
import uuid
from datetime import datetime, timezone

import pytest

from support import api, publish_amqp, reset, wait_for


@pytest.fixture(autouse=True)
def clean():
    reset()
    yield
    reset()


def _count(**params):
    with api() as c:
        return c.get("/api/events/", params=params).json()["count"]


def test_published_events_are_persisted():
    cam = f"it-{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc).isoformat()
    publish_amqp([{"camera_id": cam, "event_type": "object_entered", "class": "rabbit", "tracker_id": f"{cam}-{i}",
                   "score": 0.8, "ts": now} for i in range(25)])
    wait_for(lambda: _count(camera_id=cam) == 25, message="25 events persisted")
    with api() as c:
        s = c.get("/api/events/summary/", params={"range": "1h", "camera_id": cam}).json()
    assert s["totals"]["objects"] == 25


def test_malformed_message_does_not_block_queue():
    cam = f"it-{uuid.uuid4().hex[:6]}"
    import pika
    from support import AMQP_URL
    conn = pika.BlockingConnection(pika.URLParameters(AMQP_URL))
    conn.channel().basic_publish(exchange="deepstream.events", routing_key="", body=b"{not json")
    conn.close()
    publish_amqp([{"camera_id": cam, "event_type": "object_entered", "class": "cat", "tracker_id": "x"}])
    wait_for(lambda: _count(camera_id=cam) == 1, message="good event after bad one")


def test_class_filtered_alert_fires_only_on_that_class():
    with api() as c:
        rule = c.post("/api/alerts/", json={"name": "two dogs", "event_type": "object_entered",
                                            "condition": {"class": "dog", "threshold_count": 2,
                                                          "window_seconds": 600}}).json()
        ingest = lambda cls, t: c.post("/api/test/ingest", json={  # noqa: E731
            "camera_id": "yard", "event_type": "object_entered", "class": cls, "tracker_id": t}).json()
        assert ingest("cat", "c1")["alerts_fired"] == []
        assert ingest("cat", "c2")["alerts_fired"] == []  # old code fired here
        assert ingest("dog", "d1")["alerts_fired"] == []
        assert ingest("dog", "d2")["alerts_fired"] == [rule["id"]]
