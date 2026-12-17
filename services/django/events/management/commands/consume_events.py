import json
import logging
import signal
import sys

import pika
from django.conf import settings
from django.core.management.base import BaseCommand

from events.ingest import evaluate_alerts, persist_event, relay_event

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consume analytics events from RabbitMQ, persist, relay to WebSocket, evaluate alerts."

    def handle(self, *args, **options):
        credentials = pika.PlainCredentials(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD)
        params = pika.ConnectionParameters(
            host=settings.RABBITMQ_HOST,
            port=settings.RABBITMQ_PORT,
            credentials=credentials,
            heartbeat=30,
        )

        logger.info(
            "Connecting to RabbitMQ at %s:%s",
            settings.RABBITMQ_HOST,
            settings.RABBITMQ_PORT,
        )
        connection = pika.BlockingConnection(params)
        channel = connection.channel()
        channel.basic_qos(prefetch_count=settings.CONSUMER_PREFETCH)

        channel.exchange_declare(exchange="deepstream.events", exchange_type="fanout", durable=True)
        channel.queue_declare(queue="deepstream.events.queue", durable=True)
        channel.queue_bind(queue="deepstream.events.queue", exchange="deepstream.events")

        logger.info("Consuming events from deepstream.events.queue")

        def shutdown(_sig=None, _frame=None):
            logger.info("Shutting down event consumer")
            try:
                channel.stop_consuming()
            except Exception:
                pass
            try:
                connection.close()
            except Exception:
                pass
            sys.exit(0)

        signal.signal(signal.SIGINT, shutdown)
        signal.signal(signal.SIGTERM, shutdown)

        def handle_message(ch, method, properties, body):
            try:
                payload = json.loads(body.decode("utf-8"))
                logger.debug(
                    "Message received: camera_id=%s, event_type=%s",
                    payload.get("camera_id"),
                    payload.get("event_type"),
                )
                event = self._persist_event(payload)
                logger.debug("Event persisted: id=%s", event.id)
                self._relay_to_websocket(payload)
                logger.debug("WebSocket relay completed for event id=%s", event.id)
                self._evaluate_alerts(event, payload)
                ch.basic_ack(delivery_tag=method.delivery_tag)
                logger.debug("Message acked: delivery_tag=%s", method.delivery_tag)
            except Exception as exc:
                logger.error("Failed to process event: %s", exc, exc_info=True)
                ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
                logger.debug("Message nacked: delivery_tag=%s", method.delivery_tag)

        channel.basic_consume(queue="deepstream.events.queue", on_message_callback=handle_message, auto_ack=False)
        channel.start_consuming()

    def _persist_event(self, payload):
        return persist_event(payload)

    def _relay_to_websocket(self, payload):
        relay_event(payload)

    def _evaluate_alerts(self, event, payload):
        evaluate_alerts(event)
