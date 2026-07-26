from django.contrib import admin

from .models import (
    AnalyticsProfile,
    Camera,
    Device,
    DeviceCameraAssignment,
    Event,
    TritonServer,
)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "device_id", "hostname", "max_streams", "config_queue", "events_queue", "last_seen")
    search_fields = ("name", "device_id", "hostname")
    list_filter = ("config_queue", "events_queue")


@admin.register(Camera)
class CameraAdmin(admin.ModelAdmin):
    list_display = ("camera_id", "enabled", "width", "height", "rtsp_uri")
    list_filter = ("enabled",)
    search_fields = ("camera_id", "rtsp_uri")


@admin.register(AnalyticsProfile)
class AnalyticsProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "model_name", "triton_url", "batch_size", "min_confidence")
    search_fields = ("name", "model_name", "triton_url")


@admin.register(DeviceCameraAssignment)
class DeviceCameraAssignmentAdmin(admin.ModelAdmin):
    list_display = ("device", "camera", "analytics_profile", "enabled", "created_at")
    list_filter = ("enabled", "analytics_profile")
    search_fields = ("device__name", "camera__camera_id", "analytics_profile__name")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("camera_id", "event_type", "cls", "ts", "score", "config_version")
    list_filter = ("camera_id", "event_type", "config_version")
    search_fields = ("camera_id", "event_type", "cls", "tracker_id")
    ordering = ("-ts",)


@admin.register(TritonServer)
class TritonServerAdmin(admin.ModelAdmin):
    list_display = ("name", "url")
    search_fields = ("name", "url")

