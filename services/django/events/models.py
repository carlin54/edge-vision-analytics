from django.db import models


class ModelRecord(models.Model):
    name = models.CharField(max_length=128, unique=True)
    model_type = models.CharField(max_length=64)
    architecture = models.CharField(max_length=64, blank=True)
    class_names = models.JSONField(default=list)
    active_version = models.ForeignKey(
        "ModelVersion", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.model_type})"


class ModelVersion(models.Model):
    model = models.ForeignKey(ModelRecord, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveIntegerField()
    onnx_path = models.CharField(max_length=512, blank=True)
    pt_path = models.CharField(max_length=512, blank=True)
    input_dims = models.JSONField(default=list)
    num_classes = models.PositiveIntegerField(default=0)
    metrics = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=32, default="ready")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("model", "version")
        ordering = ["-version"]

    def __str__(self):
        return f"{self.model.name} v{self.version}"


class Device(models.Model):
    device_id = models.CharField(max_length=128, unique=True)
    name = models.CharField(max_length=128, blank=True)
    model_type = models.CharField(max_length=64, blank=True)
    model_record = models.ForeignKey(
        ModelRecord, on_delete=models.SET_NULL, null=True, blank=True, related_name="devices"
    )
    inference_mode = models.CharField(max_length=32, default="nvinfer")
    triton_url = models.CharField(max_length=256, blank=True)
    hostname = models.CharField(max_length=255, blank=True)
    max_streams = models.PositiveIntegerField(default=4)
    online = models.BooleanField(default=False)
    status = models.CharField(max_length=64, default="waiting_for_config")
    last_seen = models.DateTimeField(null=True, blank=True)
    config_queue = models.CharField(max_length=128, blank=True)
    config_version = models.PositiveIntegerField(default=0)
    current_model_version = models.ForeignKey(
        ModelVersion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    gpu_name = models.CharField(max_length=128, blank=True)
    gpu_memory_mb = models.PositiveIntegerField(default=0)
    cuda_version = models.CharField(max_length=32, blank=True)
    capture_config = models.JSONField(default=dict, blank=True)
    rtsp_output_config = models.JSONField(default=dict, blank=True)
    telemetry_cache = models.JSONField(default=dict, blank=True)

    def save(self, *args, **kwargs):
        if not self.config_queue:
            self.config_queue = f"deepstream.config.{self.device_id}"
        if not self.name:
            self.name = self.device_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.device_id})"


class Camera(models.Model):
    camera_id = models.CharField(max_length=128, unique=True)
    rtsp_uri = models.TextField()
    username = models.CharField(max_length=128, blank=True)
    password = models.CharField(max_length=128, blank=True)
    width = models.PositiveIntegerField(default=1920)
    height = models.PositiveIntegerField(default=1080)
    enabled = models.BooleanField(default=True)
    calibration = models.JSONField(default=dict, blank=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.camera_id


class AnalyticsProfile(models.Model):
    name = models.CharField(max_length=128, unique=True)
    config = models.JSONField(default=dict, blank=True)
    applicable_model_types = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.name


class DeviceCameraAssignment(models.Model):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="assignments")
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, related_name="assignments")
    analytics_profile = models.ForeignKey(
        AnalyticsProfile, on_delete=models.PROTECT, related_name="assignments"
    )
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["camera"], name="unique_camera_assignment"),
        ]

    def __str__(self):
        return f"{self.device} → {self.camera}"


class Event(models.Model):
    device_id = models.CharField(max_length=128, blank=True)
    camera_id = models.CharField(max_length=128)
    event_type = models.CharField(max_length=64)
    cls = models.CharField(max_length=64, blank=True)
    tracker_id = models.CharField(max_length=64, blank=True)
    score = models.FloatField(null=True, blank=True)
    speed_kmh = models.FloatField(null=True, blank=True)
    direction = models.CharField(max_length=32, blank=True)
    ts = models.DateTimeField()
    zone_id = models.CharField(max_length=64, blank=True)
    line_id = models.CharField(max_length=64, blank=True)
    config_version = models.IntegerField(default=0)
    bbox = models.JSONField(default=dict, blank=True)
    attrs = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["camera_id", "ts"]),
            models.Index(fields=["event_type", "ts"]),
            models.Index(fields=["cls", "ts"]),
        ]

    def __str__(self):
        return f"{self.camera_id} {self.event_type} {self.ts.isoformat()}"


class FrameCapture(models.Model):
    device_id = models.CharField(max_length=128)
    camera_id = models.CharField(max_length=128)
    timestamp = models.DateTimeField()
    full_frame_path = models.CharField(max_length=512)
    crop_path = models.CharField(max_length=512, blank=True)
    cls = models.CharField(max_length=64)
    tracker_id = models.CharField(max_length=64, blank=True)
    confidence = models.FloatField()
    all_bboxes = models.JSONField(default=list, blank=True)
    dataset = models.ForeignKey(
        "Dataset", on_delete=models.SET_NULL, null=True, blank=True, related_name="captures"
    )
    routed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["camera_id", "timestamp"]),
        ]


class Dataset(models.Model):
    name = models.CharField(max_length=128, unique=True)
    class_names = models.JSONField(default=list)
    description = models.TextField(blank=True)
    image_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class DatasetImage(models.Model):
    dataset = models.ForeignKey(Dataset, on_delete=models.CASCADE, related_name="images")
    image_path = models.CharField(max_length=512)
    image_hash = models.CharField(max_length=64, blank=True, db_index=True)
    annotations = models.JSONField(default=list, blank=True)
    source = models.CharField(max_length=32, default="manual")
    created_at = models.DateTimeField(auto_now_add=True)


class TrainingJob(models.Model):
    model = models.ForeignKey(ModelRecord, on_delete=models.CASCADE, related_name="training_jobs")
    datasets = models.ManyToManyField(Dataset, related_name="training_jobs")
    hyperparams = models.JSONField(default=dict, blank=True)
    base_weights_path = models.CharField(max_length=512, blank=True)
    status = models.CharField(max_length=32, default="queued")
    progress = models.JSONField(default=dict, blank=True)
    container_id = models.CharField(max_length=128, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class EngineFile(models.Model):
    gpu_name = models.CharField(max_length=128)
    model_version = models.ForeignKey(ModelVersion, on_delete=models.CASCADE, related_name="engines")
    engine_file_path = models.CharField(max_length=512)
    file_size_bytes = models.BigIntegerField(default=0)
    device_id = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["gpu_name", "model_version"], name="unique_engine_per_gpu_version"),
        ]


class AlertRule(models.Model):
    name = models.CharField(max_length=128)
    event_type = models.CharField(max_length=64)
    condition = models.JSONField(default=dict)
    enabled = models.BooleanField(default=True)
    last_triggered = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class AlertTrigger(models.Model):
    alert_rule = models.ForeignKey(AlertRule, on_delete=models.CASCADE, related_name="triggers")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="alert_triggers")
    triggered_at = models.DateTimeField(auto_now_add=True)
    context = models.JSONField(default=dict, blank=True)


class CaptureRoute(models.Model):
    camera = models.ForeignKey(Camera, on_delete=models.CASCADE, null=True, blank=True, related_name="routes")
    class_filter = models.CharField(max_length=64)
    target_dataset = models.ForeignKey(Dataset, on_delete=models.CASCADE, related_name="routes")
    enabled = models.BooleanField(default=True)
