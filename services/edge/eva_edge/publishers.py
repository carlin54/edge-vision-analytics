"""Where events go: RabbitMQ (production path), stdout, or a JSONL file."""
from __future__ import annotations

import json
import logging
import sys
import time

log = logging.getLogger(__name__)
EXCHANGE = "deepstream.events"  # consumed by Django's consume_events


class StdoutPublisher:
    def publish(self, payload: dict) -> None:
        sys.stdout.write(json.dumps(payload) + "\n")
        sys.stdout.flush()

    def close(self) -> None:
        pass


class JsonlPublisher(StdoutPublisher):
    def __init__(self, path: str):
        self.f = open(path, "a", encoding="utf-8")

    def publish(self, payload: dict) -> None:
        self.f.write(json.dumps(payload) + "\n")
        self.f.flush()

    def close(self) -> None:
        self.f.close()


class AmqpPublisher:
    """Publishes to the fanout exchange; reconnects with backoff on failure."""

    def __init__(self, url: str, retries: int = 30):
        import pika

        self.params = pika.URLParameters(url)
        self.retries = retries
        self.conn = self.channel = None
        self._connect()

    def _connect(self) -> None:
        import pika

        for attempt in range(self.retries):
            try:
                self.conn = pika.BlockingConnection(self.params)
                self.channel = self.conn.channel()
                self.channel.exchange_declare(exchange=EXCHANGE, exchange_type="fanout", durable=True)
                log.info("Connected to RabbitMQ")
                return
            except pika.exceptions.AMQPConnectionError as exc:
                wait = min(10, 1 + attempt)
                log.warning("RabbitMQ not ready (%s); retrying in %ss", exc, wait)
                time.sleep(wait)
        raise RuntimeError("Could not connect to RabbitMQ")

    def publish(self, payload: dict) -> None:
        import pika

        body = json.dumps(payload)
        for _ in range(2):
            try:
                self.channel.basic_publish(exchange=EXCHANGE, routing_key="", body=body,
                                           properties=pika.BasicProperties(content_type="application/json",
                                                                           delivery_mode=2))
                return
            except (pika.exceptions.AMQPError, OSError) as exc:
                log.warning("Publish failed (%s); reconnecting", exc)
                self._connect()

    def close(self) -> None:
        if self.conn and self.conn.is_open:
            self.conn.close()
