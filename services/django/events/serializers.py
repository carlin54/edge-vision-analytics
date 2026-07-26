from rest_framework import serializers

from .models import (
    AlertRule,
    AlertTrigger,
    AnalyticsProfile,
    Camera,
    CaptureRoute,
    Dataset,
    DatasetImage,
    Device,
    DeviceCameraAssignment,
    EngineFile,
    Event,
    FrameCapture,
    ModelRecord,
    ModelVersion,
    TrainingJob,
)


class CameraSerializer(serializers.ModelSerializer):
    class Meta:
        model = Camera
        fields = "__all__"


class AnalyticsProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalyticsProfile
        fields = "__all__"


class ModelVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModelVersion
        fields = "__all__"


class ModelRecordSerializer(serializers.ModelSerializer):
    versions = ModelVersionSerializer(many=True, read_only=True)

    class Meta:
        model = ModelRecord
        fields = "__all__"


class ModelRecordListSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModelRecord
        fields = ["id", "name", "model_type", "architecture", "class_names", "active_version", "created_at"]


class DeviceSerializer(serializers.ModelSerializer):
    stream_urls = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = "__all__"

    def get_stream_urls(self, obj):
        if not obj.online or not obj.rtsp_output_config.get("enabled"):
            return []
        port = obj.rtsp_output_config.get("port", 8554)
        base_path = obj.rtsp_output_config.get("base_path", "/stream")
        urls = {}
        for assignment in obj.assignments.filter(enabled=True).select_related("camera"):
            cam_id = assignment.camera.camera_id
            urls[cam_id] = f"rtsp://{obj.hostname}:{port}{base_path}/{cam_id}"
        return urls


class AssignmentInputSerializer(serializers.Serializer):
    camera_id = serializers.IntegerField()
    analytics_profile_id = serializers.IntegerField()
    enabled = serializers.BooleanField(default=True)


class DeviceAssignSerializer(serializers.Serializer):
    assignments = AssignmentInputSerializer(many=True)


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = "__all__"


class FrameCaptureSerializer(serializers.ModelSerializer):
    class Meta:
        model = FrameCapture
        fields = "__all__"


class DatasetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Dataset
        fields = "__all__"


class DatasetImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = DatasetImage
        fields = "__all__"


class TrainingJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingJob
        fields = "__all__"


class TrainingJobCreateSerializer(serializers.Serializer):
    model_id = serializers.IntegerField()
    dataset_ids = serializers.ListField(child=serializers.IntegerField())
    base_weights_path = serializers.CharField(required=False, default="")
    hyperparams = serializers.DictField(required=False, default=dict)


class EngineFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = EngineFile
        fields = "__all__"


class AlertRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertRule
        fields = "__all__"


class AlertTriggerSerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertTrigger
        fields = "__all__"


class CaptureRouteSerializer(serializers.ModelSerializer):
    class Meta:
        model = CaptureRoute
        fields = "__all__"
