import json
import logging
import signal
import sys
from datetime import datetime, timedelta

import pika
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import AlertRule, AlertTrigger, Event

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
        self.channel_layer = get_channel_layer()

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
        ts = payload.get("ts")
        if ts:
            normalized = ts.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(normalized)
            event_ts = parsed if parsed.tzinfo else timezone.make_aware(parsed)
        else:
            event_ts = timezone.now()

        return Event.objects.create(
            device_id=payload.get("device_id", ""),
            camera_id=payload.get("camera_id", ""),
            event_type=payload.get("event_type", ""),
            cls=payload.get("class", ""),
            tracker_id=payload.get("tracker_id", ""),
            score=payload.get("score"),
            speed_kmh=payload.get("speed_kmh"),
            direction=payload.get("direction", ""),
            ts=event_ts,
            zone_id=payload.get("zone_id", ""),
            line_id=payload.get("line_id", ""),
            config_version=payload.get("config_version", 0),
            bbox=payload.get("bbox", {}),
            attrs=payload.get("attrs", {}),
        )

    def _relay_to_websocket(self, payload):
        async_to_sync(self.channel_layer.group_send)(
            "events",
            {"type": "event.message", "data": payload},
        )

    def _evaluate_alerts(self, event, payload):
        rules = AlertRule.objects.filter(enabled=True, event_type=event.event_type)
        for rule in rules:
            condition = rule.condition
            camera_filter = condition.get("camera_id")
            if camera_filter and camera_filter != event.camera_id:
                logger.debug(
                    "Rule %s skipped: camera_id filter %s does not match %s",
                    rule.id,
                    camera_filter,
                    event.camera_id,
                )
                continue
            class_filter = condition.get("class")
            if class_filter and class_filter != event.cls:
                logger.debug(
                    "Rule %s skipped: class filter %s does not match %s",
                    rule.id,
                    class_filter,
                    event.cls,
                )
                continue

            threshold_count = condition.get("threshold_count", 1)
            window_seconds = condition.get("window_seconds", 60)

            window_start = timezone.now() - timedelta(seconds=window_seconds)
            count = Event.objects.filter(
                event_type=event.event_type,
                camera_id=event.camera_id if camera_filter else event.camera_id,
                ts__gte=window_start,
            ).count()

            if count >= threshold_count:
                logger.debug(
                    "Rule %s threshold met: count=%s >= threshold=%s (window=%ss)",
                    rule.id,
                    count,
                    threshold_count,
                    window_seconds,
                )
                AlertTrigger.objects.create(
                    alert_rule=rule,
                    event=event,
                    context={"count": count, "window_seconds": window_seconds},
                )
                rule.last_triggered = timezone.now()
                rule.save(update_fields=["last_triggered"])

                async_to_sync(self.channel_layer.group_send)(
                    "alerts",
                    {
                        "type": "alert.triggered",
                        "data": {
                            "rule_id": rule.id,
                            "rule_name": rule.name,
                            "event_id": event.id,
                            "count": count,
                            "triggered_at": timezone.now().isoformat(),
                        },
                    },
                )
            else:
                logger.debug(
                    "Rule %s threshold not met: count=%s < threshold=%s (window=%ss)",
                    rule.id,
                    count,
                    threshold_count,
                    window_seconds,
                )
