"""Publish one detection event to RabbitMQ, the way an edge node does.

    pip install pika
    python examples/events/publish_event.py --camera garden --cls rabbit

It appears in the console's live feed within a second, and in the charts at the
next refresh. Use it to check a deployment, or as a template for your own
detector: anything that sends this JSON to the `deepstream.events` fanout
exchange is an edge node as far as the platform is concerned.
"""
import argparse
import json
import uuid
from datetime import datetime, timezone

import pika


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--amqp-url", default="amqp://guest:guest@localhost:5672/%2F")
    p.add_argument("--camera", default="garden")
    p.add_argument("--cls", default="rabbit", choices=["rabbit", "car", "cat", "dog"])
    p.add_argument("--event", default="object_entered", choices=["object_entered", "object_exited", "line_crossing"])
    p.add_argument("--score", type=float, default=0.9)
    a = p.parse_args()

    event = {
        "device_id": "example-script",
        "camera_id": a.camera,
        "event_type": a.event,
        "class": a.cls,
        "tracker_id": f"{a.camera}-example-{uuid.uuid4().hex[:6]}",
        "score": a.score,
        "ts": datetime.now(timezone.utc).isoformat(),
        "bbox": {"x": 0.4, "y": 0.4, "w": 0.2, "h": 0.2},
        "attrs": {"source": "examples/events/publish_event.py"},
    }
    conn = pika.BlockingConnection(pika.URLParameters(a.amqp_url))
    ch = conn.channel()
    ch.exchange_declare(exchange="deepstream.events", exchange_type="fanout", durable=True)
    ch.basic_publish(exchange="deepstream.events", routing_key="", body=json.dumps(event))
    conn.close()
    print(json.dumps(event, indent=2))


if __name__ == "__main__":
    main()
