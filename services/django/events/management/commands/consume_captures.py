import json
import logging
import signal
import sys

import pika
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import FrameCapture
from events.services import route_capture_to_dataset

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consume capture metadata from RabbitMQ, index in DB, auto-route to datasets."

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
        channel.queue_declare(queue="deepstream.captures", durable=True)

        logger.info("Consuming captures from deepstream.captures")

        def shutdown(_sig=None, _frame=None):
            logger.info("Shutting down captures consumer")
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
                    "Capture received: camera_id=%s, cls=%s, device_id=%s",
                    payload.get("camera_id"),
                    payload.get("class"),
                    payload.get("device_id"),
                )
                self._process_capture(payload)
                ch.basic_ack(delivery_tag=method.delivery_tag)
            except Exception as exc:
                logger.error("Failed to process capture: %s", exc, exc_info=True)
                ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)

        channel.basic_consume(queue="deepstream.captures", on_message_callback=handle_message, auto_ack=False)
        channel.start_consuming()

    def _process_capture(self, payload):
        ts_str = payload.get("timestamp")
        if ts_str:
            from datetime import datetime
            normalized = ts_str.replace("Z", "+00:00")
            ts = datetime.fromisoformat(normalized)
            if not ts.tzinfo:
                ts = timezone.make_aware(ts)
        else:
            ts = timezone.now()

        capture = FrameCapture.objects.create(
            device_id=payload.get("device_id", ""),
            camera_id=payload.get("camera_id", ""),
            timestamp=ts,
            full_frame_path=payload.get("full_frame_path", ""),
            crop_path=payload.get("crop_path", ""),
            cls=payload.get("class", ""),
            tracker_id=payload.get("tracker_id", ""),
            confidence=float(payload.get("confidence", 0)),
            all_bboxes=payload.get("all_bboxes", []),
        )

        logger.debug("Capture persisted: id=%s, camera_id=%s", capture.id, capture.camera_id)
        route_result = route_capture_to_dataset(capture)
        logger.debug("Routing result for capture id=%s: %s", capture.id, route_result)
