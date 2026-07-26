import json
import logging

from channels.generic.websocket import AsyncWebsocketConsumer

logger = logging.getLogger(__name__)


class EventConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.camera_id = self.scope["query_string"].decode().split("camera_id=")[-1].split("&")[0] if "camera_id" in self.scope["query_string"].decode() else None
        self.event_type = None
        qs = self.scope["query_string"].decode()
        if "event_type=" in qs:
            self.event_type = qs.split("event_type=")[-1].split("&")[0]

        await self.channel_layer.group_add("events", self.channel_name)
        await self.accept()
        logger.debug("EventConsumer.connect: camera_id=%s, event_type=%s, channel_name=%s", self.camera_id, self.event_type, self.channel_name)

    async def disconnect(self, close_code):
        logger.debug("EventConsumer.disconnect: close_code=%s", close_code)
        await self.channel_layer.group_discard("events", self.channel_name)

    async def event_message(self, event):
        data = event["data"]
        if self.camera_id and data.get("camera_id") != self.camera_id:
            return
        if self.event_type and data.get("event_type") != self.event_type:
            return
        logger.debug("EventConsumer.event_message: sending event_type=%s, camera_id=%s", data.get("event_type"), data.get("camera_id"))
        await self.send(text_data=json.dumps(data))


class DeviceConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add("devices", self.channel_name)
        await self.accept()
        logger.debug("DeviceConsumer.connect: channel_name=%s", self.channel_name)

    async def disconnect(self, close_code):
        logger.debug("DeviceConsumer.disconnect: close_code=%s", close_code)
        await self.channel_layer.group_discard("devices", self.channel_name)

    async def device_status(self, event):
        logger.debug("DeviceConsumer.device_status: device_id=%s", event["data"].get("device_id"))
        await self.send(text_data=json.dumps(event["data"]))


class TrainingConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.job_id = self.scope["url_route"]["kwargs"]["job_id"]
        self.group_name = f"training_{self.job_id}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        logger.debug("TrainingConsumer.connect: job_id=%s, group_name=%s", self.job_id, self.group_name)

    async def disconnect(self, close_code):
        logger.debug("TrainingConsumer.disconnect: close_code=%s", close_code)
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def training_progress(self, event):
        logger.debug("TrainingConsumer.training_progress: job_id=%s", self.job_id)
        await self.send(text_data=json.dumps(event["data"]))


class AlertConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add("alerts", self.channel_name)
        await self.accept()
        logger.debug("AlertConsumer.connect: channel_name=%s", self.channel_name)

    async def disconnect(self, close_code):
        logger.debug("AlertConsumer.disconnect: close_code=%s", close_code)
        await self.channel_layer.group_discard("alerts", self.channel_name)

    async def alert_triggered(self, event):
        logger.debug("AlertConsumer.alert_triggered: rule=%s", event["data"].get("rule"))
        await self.send(text_data=json.dumps(event["data"]))
