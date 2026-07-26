from django.urls import path

from .consumers import AlertConsumer, DeviceConsumer, EventConsumer, TrainingConsumer

websocket_urlpatterns = [
    path("ws/events/", EventConsumer.as_asgi()),
    path("ws/devices/", DeviceConsumer.as_asgi()),
    path("ws/training/<int:job_id>/", TrainingConsumer.as_asgi()),
    path("ws/alerts/", AlertConsumer.as_asgi()),
]
