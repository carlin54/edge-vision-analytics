import json
import logging
import signal
import sys
import time

import pika
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import Device

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Consume heartbeats from RabbitMQ using SelectConnection with periodic offline sweep."

    def handle(self, *args, **options):
        self.channel_layer = get_channel_layer()
        self.last_sweep = time.time()
        self.running = True

        credentials = pika.PlainCredentials(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD)
        params = pika.ConnectionParameters(
            host=settings.RABBITMQ_HOST,
            port=settings.RABBITMQ_PORT,
            credentials=credentials,
            heartbeat=30,
        )

        logger.info(
            "Connecting to RabbitMQ at %s:%s (SelectConnection)",
            settings.RABBITMQ_HOST,
            settings.RABBITMQ_PORT,
        )

        self.connection = pika.SelectConnection(
            parameters=params,
            on_open_callback=self._on_connection_open,
            on_open_error_callback=self._on_connection_error,
            on_close_callback=self._on_connection_closed,
        )

        def shutdown(_sig=None, _frame=None):
            self.running = False
            self.connection.ioloop.stop()
            sys.exit(0)

        signal.signal(signal.SIGINT, shutdown)
        signal.signal(signal.SIGTERM, shutdown)

        logger.info("Starting heartbeat consumer (SelectConnection)")
        self.connection.ioloop.start()

    def _on_connection_open(self, connection):
        logger.info("RabbitMQ connection opened")
        connection.channel(on_open_callback=self._on_channel_open)

    def _on_connection_error(self, connection, err):
        logger.error("RabbitMQ connection error: %s", err, exc_info=True)
        self.connection.ioloop.stop()

    def _on_connection_closed(self, connection, reason):
        logger.info("RabbitMQ connection closed: %s", reason)
        self.connection.ioloop.stop()

    def _on_channel_open(self, channel):
        logger.debug("Channel opened")
        self.channel = channel
        channel.exchange_declare(
            exchange="deepstream.heartbeat",
            exchange_type="fanout",
            durable=True,
            callback=self._on_exchange_declared,
        )

    def _on_exchange_declared(self, frame):
        logger.debug("Exchange declared: deepstream.heartbeat")
        self.channel.queue_declare(
            queue="deepstream.heartbeat.queue",
            durable=True,
            callback=self._on_queue_declared,
        )

    def _on_queue_declared(self, frame):
        logger.debug("Queue declared: deepstream.heartbeat.queue")
        self.channel.queue_bind(
            queue="deepstream.heartbeat.queue",
            exchange="deepstream.heartbeat",
            callback=self._on_queue_bound,
        )

    def _on_queue_bound(self, frame):
        logger.debug("Queue bound: deepstream.heartbeat.queue -> deepstream.heartbeat")
        self.channel.basic_qos(prefetch_count=100)
        self.channel.basic_consume(
            queue="deepstream.heartbeat.queue",
            on_message_callback=self._on_heartbeat,
            auto_ack=True,
        )
        self._schedule_sweep()

    def _on_heartbeat(self, channel, method, properties, body):
        try:
            payload = json.loads(body.decode("utf-8"))
            self._process_heartbeat(payload)
        except Exception as exc:
            logger.error("Heartbeat processing error: %s", exc, exc_info=True)

    def _process_heartbeat(self, payload):
        device_id = payload.get("device_id")
        if not device_id:
            return

        status = payload.get("status", "running")
        logger.debug("Heartbeat received: device_id=%s, status=%s", device_id, status)

        now = timezone.now()
        Device.objects.filter(device_id=device_id).update(
            last_seen=now,
            online=True,
            status=status,
            telemetry_cache=payload,
        )

        async_to_sync(self.channel_layer.group_send)(
            "devices",
            {"type": "device.status", "data": payload},
        )

    def _schedule_sweep(self):
        if self.running:
            self.connection.ioloop.call_later(1.0, self._sweep_offline)

    def _sweep_offline(self):
        threshold = timezone.now() - timezone.timedelta(seconds=3)
        offline_devices = Device.objects.filter(online=True, last_seen__lt=threshold)
        count = offline_devices.count()
        if count > 0:
            logger.debug("Offline sweep: marking %s device(s) offline", count)
        for device in offline_devices:
            device.online = False
            device.save(update_fields=["online"])
            async_to_sync(self.channel_layer.group_send)(
                "devices",
                {
                    "type": "device.status",
                    "data": {"device_id": device.device_id, "status": "offline", "online": False},
                },
            )
        self._schedule_sweep()
