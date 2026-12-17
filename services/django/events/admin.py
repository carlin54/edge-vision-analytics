from django.contrib import admin

from .models import (
    AlertRule,
    AnalyticsProfile,
    Camera,
    Dataset,
    Device,
    DeviceCameraAssignment,
    Event,
    ModelRecord,
    ModelVersion,
    TrainingJob,
)


@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "device_id", "hostname", "status", "online", "max_streams", "last_seen")
    search_fields = ("name", "device_id", "hostname")
    list_filter = ("online", "status")


@admin.register(Camera)
class CameraAdmin(admin.ModelAdmin):
    list_display = ("camera_id", "enabled", "width", "height")
    list_filter = ("enabled",)
    search_fields = ("camera_id",)
    exclude = ("password",)


@admin.register(AnalyticsProfile)
class AnalyticsProfileAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(DeviceCameraAssignment)
class DeviceCameraAssignmentAdmin(admin.ModelAdmin):
    list_display = ("device", "camera", "analytics_profile", "enabled")
    list_filter = ("enabled", "analytics_profile")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("camera_id", "event_type", "cls", "tracker_id", "ts", "score")
    list_filter = ("event_type", "cls", "camera_id")
    search_fields = ("camera_id", "event_type", "cls", "tracker_id")
    ordering = ("-ts",)


admin.site.register([AlertRule, Dataset, ModelRecord, ModelVersion, TrainingJob])
