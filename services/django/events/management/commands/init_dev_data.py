import os

from django.core.management.base import BaseCommand

from events.models import (
    AnalyticsProfile,
    Camera,
    Device,
    DeviceCameraAssignment,
    ModelRecord,
    ModelVersion,
)


class Command(BaseCommand):
    help = "Initialize dev data: device, cameras, model, analytics profile, assignments."

    def handle(self, *args, **options):
        device_id = os.environ.get("DEVICE_ID", "edge-node-1")
        model_type = os.environ.get("MODEL_TYPE", "vehicle-det")
        base_rtsp = os.environ.get("TEST_RTSP_BASE", "rtsp://rtsp-file-streamer:8554/stream")
        num_streams = int(os.environ.get("TEST_NUM_STREAMS", "4"))
        width = int(os.environ.get("TEST_WIDTH", "1920"))
        height = int(os.environ.get("TEST_HEIGHT", "1080"))

        model_record, _ = ModelRecord.objects.update_or_create(
            name="vehicle-detector-v1",
            defaults={
                "model_type": model_type,
                "architecture": "yolov8m",
                "class_names": ["car", "truck", "bus", "motorcycle", "bicycle"],
            },
        )

        mv, _ = ModelVersion.objects.update_or_create(
            model=model_record,
            version=1,
            defaults={
                "onnx_path": "/data/models/base/yolov8/yolov8m.onnx",
                "input_dims": [3, 640, 640],
                "num_classes": 5,
            },
        )

        if not model_record.active_version:
            model_record.active_version = mv
            model_record.save(update_fields=["active_version"])

        device, _ = Device.objects.update_or_create(
            device_id=device_id,
            defaults={
                "name": device_id,
                "model_type": model_type,
                "model_record": model_record,
                "max_streams": num_streams,
                "inference_mode": "nvinfer",
                "capture_config": {
                    "enabled": True,
                    "track_expiry_frames": 900,
                    "max_concurrent_tracks": 10,
                    "strategy": "lowest_confidence_per_track",
                    "target_dataset_id": None,
                },
                "rtsp_output_config": {
                    "enabled": True,
                    "port": 8554,
                    "base_path": "/stream",
                    "bitrate": 4000000,
                    "codec": "h264",
                },
            },
        )

        profile, _ = AnalyticsProfile.objects.update_or_create(
            name="default-vehicle",
            defaults={
                "config": {
                    "analytics": [
                        {
                            "type": "line_crossing",
                            "line_id": "line-1",
                            "points": [[100, 500], [1800, 500]],
                            "direction": "both",
                        }
                    ]
                },
                "applicable_model_types": ["vehicle-det"],
            },
        )

        cameras = []
        for i in range(1, num_streams + 1):
            cam_id = f"cam-rtsp-{i}"
            uri = f"{base_rtsp}{i}"
            cam, _ = Camera.objects.update_or_create(
                camera_id=cam_id,
                defaults={
                    "rtsp_uri": uri,
                    "width": width,
                    "height": height,
                    "enabled": True,
                    "description": f"Dev RTSP test stream {i}",
                },
            )
            cameras.append(cam)

        DeviceCameraAssignment.objects.filter(device=device).delete()
        for cam in cameras:
            DeviceCameraAssignment.objects.create(
                device=device,
                camera=cam,
                analytics_profile=profile,
                enabled=True,
            )

        self.stdout.write(self.style.SUCCESS(
            f"Dev data initialized: device={device_id}, cameras={len(cameras)}, model={model_record.name}"
        ))
