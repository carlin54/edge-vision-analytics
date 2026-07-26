import json
import logging
import signal
import sys

import pika
from django.conf import settings
from django.core.management.base import BaseCommand

from events.models import Device
from events.services import build_config_payload, publish_config

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consume device registration messages from RabbitMQ."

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
        channel.basic_qos(prefetch_count=10)
        channel.queue_declare(queue="deepstream.register", durable=True)

        logger.info("Consuming registrations from deepstream.register")

        def shutdown(_sig=None, _frame=None):
            logger.info("Shutting down registrations consumer")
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
                self._process_registration(payload)
                ch.basic_ack(delivery_tag=method.delivery_tag)
            except Exception as exc:
                logger.error("Failed to process registration: %s", exc, exc_info=True)
                ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)

        channel.basic_consume(queue="deepstream.register", on_message_callback=handle_message, auto_ack=False)
        channel.start_consuming()

    def _process_registration(self, payload):
        device_id = payload.get("device_id", "")
        if not device_id:
            logger.debug("Registration skipped: empty device_id")
            return

        device, created = Device.objects.update_or_create(
            device_id=device_id,
            defaults={
                "hostname": payload.get("hostname", ""),
                "model_type": payload.get("model_type", ""),
                "max_streams": payload.get("max_streams", 4),
                "gpu_name": payload.get("gpu_name", ""),
                "gpu_memory_mb": payload.get("gpu_memory_mb", 0),
                "cuda_version": payload.get("cuda_version", ""),
                "inference_mode": payload.get("inference_mode", "nvinfer"),
                "online": True,
            },
        )

        logger.debug(
            "Device registration: device_id=%s, created=%s",
            device_id,
            created,
        )

        config_queue = f"deepstream.config.{device_id}"
        if device.config_queue != config_queue:
            device.config_queue = config_queue
            device.save(update_fields=["config_queue"])

        connection = pika.BlockingConnection(
            pika.ConnectionParameters(
                host=settings.RABBITMQ_HOST,
                port=settings.RABBITMQ_PORT,
                credentials=pika.PlainCredentials(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD),
            )
        )
        ch = connection.channel()
        ch.queue_declare(queue=config_queue, durable=True)
        logger.debug("Config queue declared: %s", config_queue)
        connection.close()

        if device.assignments.exists() and device.model_record:
            config = build_config_payload(device)
            publish_config(config_queue, config)
            logger.debug("Config pushed to device_id=%s via queue=%s", device_id, config_queue)
        else:
            logger.debug(
                "Config push skipped for device_id=%s: assignments_exist=%s, model_record=%s",
                device_id,
                device.assignments.exists(),
                device.model_record,
            )
