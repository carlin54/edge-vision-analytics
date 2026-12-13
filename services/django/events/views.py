import hashlib
import logging
import subprocess
from pathlib import Path

import numpy as np
from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from scipy.linalg import lstsq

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
from .serializers import (
    AlertRuleSerializer,
    AlertTriggerSerializer,
    AnalyticsProfileSerializer,
    CameraSerializer,
    CaptureRouteSerializer,
    DatasetImageSerializer,
    DatasetSerializer,
    DeviceAssignSerializer,
    DeviceSerializer,
    EngineFileSerializer,
    EventSerializer,
    FrameCaptureSerializer,
    ModelRecordListSerializer,
    ModelRecordSerializer,
    ModelVersionSerializer,
    TrainingJobCreateSerializer,
    TrainingJobSerializer,
)
from . import detection_analytics
from .ingest import evaluate_alerts, persist_event, relay_event
from .services import build_config_payload, publish_config

logger = logging.getLogger(__name__)


class CameraViewSet(viewsets.ModelViewSet):
    queryset = Camera.objects.all()
    serializer_class = CameraSerializer

    def destroy(self, request, *args, **kwargs):
        camera = self.get_object()
        has_assignments = camera.assignments.exists()
        logger.debug("CameraViewSet.destroy: camera_id=%s, has_assignments=%s", camera.pk, has_assignments)
        if has_assignments:
            logger.warning("CameraViewSet.destroy: blocked deletion of camera_id=%s due to existing assignments", camera.pk)
            return Response(
                {"error": "Camera is currently assigned. Unassign first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        logger.info("CameraViewSet.destroy: deleting camera_id=%s", camera.pk)
        return super().destroy(request, *args, **kwargs)

    @action(detail=True, methods=["get", "post"])
    def calibration(self, request, pk=None):
        camera = self.get_object()
        logger.debug("CameraViewSet.calibration: method=%s, camera_id=%s", request.method, camera.pk)
        if request.method == "GET":
            return Response(camera.calibration)
        points = request.data.get("points", [])
        logger.info("CameraViewSet.calibration: camera_id=%s, point_count=%s", camera.pk, len(points))
        camera.calibration = {"points": points}
        if len(points) >= 4:
            homography = compute_homography(points)
            camera.calibration["homography_matrix"] = homography
            logger.debug("CameraViewSet.calibration: homography computed=%s", homography is not None)
        camera.save()
        push_config_for_camera(camera)
        return Response(camera.calibration)

    @action(detail=True, methods=["get"])
    def snapshot(self, request, pk=None):
        camera = self.get_object()
        logger.debug("CameraViewSet.snapshot: camera_id=%s", camera.pk)
        uri = camera.rtsp_uri
        if camera.username:
            parts = uri.split("://", 1)
            uri = f"{parts[0]}://{camera.username}:{camera.password}@{parts[1]}"
        try:
            result = subprocess.run(
                [
                    "ffmpeg", "-rtsp_transport", "tcp",
                    "-i", uri, "-frames:v", "1",
                    "-f", "image2", "-c:v", "mjpeg", "pipe:1",
                ],
                capture_output=True,
                timeout=10,
            )
            if result.returncode != 0:
                logger.error("CameraViewSet.snapshot: ffmpeg failed for camera_id=%s, returncode=%s", camera.pk, result.returncode)
                return Response({"error": "Failed to capture frame"}, status=500)
            logger.info("CameraViewSet.snapshot: success for camera_id=%s", camera.pk)
            return HttpResponse(result.stdout, content_type="image/jpeg")
        except subprocess.TimeoutExpired:
            logger.error("CameraViewSet.snapshot: timeout for camera_id=%s", camera.pk)
            return Response({"error": "Timeout capturing frame"}, status=504)


class DeviceViewSet(viewsets.ModelViewSet):
    queryset = Device.objects.all()
    serializer_class = DeviceSerializer
    http_method_names = ["get", "post", "put", "head"]

    def update(self, request, *args, **kwargs):
        device = self.get_object()
        model_record_id = request.data.get("model_record")
        logger.debug("DeviceViewSet.update: device_id=%s, model_record_id=%s", device.pk, model_record_id)
        if model_record_id:
            try:
                mr = ModelRecord.objects.get(pk=model_record_id)
            except ModelRecord.DoesNotExist:
                logger.warning("DeviceViewSet.update: ModelRecord not found, id=%s", model_record_id)
                return Response({"error": "ModelRecord not found"}, status=400)
            if device.model_type and mr.model_type != device.model_type:
                logger.warning("DeviceViewSet.update: model_type mismatch for device_id=%s, device.model_type=%s, mr.model_type=%s", device.pk, device.model_type, mr.model_type)
                return Response(
                    {"error": "model_record.model_type must match device.model_type"},
                    status=400,
                )
            logger.info("DeviceViewSet.update: device_id=%s changing model_record to %s", device.pk, model_record_id)
        response = super().update(request, *args, **kwargs)
        device.refresh_from_db()
        if device.assignments.exists():
            push_device_config(device)
        return response

    @action(detail=True, methods=["post"])
    def assign(self, request, pk=None):
        device = self.get_object()
        logger.debug("DeviceViewSet.assign: device_id=%s", device.pk)
        ser = DeviceAssignSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        assignments_data = ser.validated_data["assignments"]
        logger.info("DeviceViewSet.assign: device_id=%s, assignment_count=%s", device.pk, len(assignments_data))

        if not device.model_record:
            logger.warning("DeviceViewSet.assign: device_id=%s has no model_record set", device.pk)
            return Response({"error": "device.model_record must be set"}, status=400)

        version = device.current_model_version or device.model_record.active_version
        if not version:
            logger.warning("DeviceViewSet.assign: device_id=%s has no model version available", device.pk)
            return Response({"error": "No model version available"}, status=400)

        if len(assignments_data) > device.max_streams:
            logger.warning("DeviceViewSet.assign: device_id=%s exceeds max_streams=%s with count=%s", device.pk, device.max_streams, len(assignments_data))
            return Response(
                {"error": f"Exceeds max_streams ({device.max_streams})"},
                status=400,
            )

        for item in assignments_data:
            existing = DeviceCameraAssignment.objects.filter(
                camera_id=item["camera_id"]
            ).exclude(device=device).first()
            if existing:
                logger.warning("DeviceViewSet.assign: camera_id=%s already assigned to device=%s", item["camera_id"], existing.device.device_id)
                return Response(
                    {"error": f"Camera {item['camera_id']} already assigned to {existing.device.device_id}"},
                    status=400,
                )
            profile = AnalyticsProfile.objects.filter(pk=item["analytics_profile_id"]).first()
            if profile and profile.applicable_model_types:
                if device.model_type not in profile.applicable_model_types:
                    logger.warning("DeviceViewSet.assign: profile '%s' not applicable to model_type '%s'", profile.name, device.model_type)
                    return Response(
                        {"error": f"Profile '{profile.name}' not applicable to model_type '{device.model_type}'"},
                        status=400,
                    )

        DeviceCameraAssignment.objects.filter(device=device).delete()
        for item in assignments_data:
            DeviceCameraAssignment.objects.create(
                device=device,
                camera_id=item["camera_id"],
                analytics_profile_id=item["analytics_profile_id"],
                enabled=item.get("enabled", True),
            )

        push_device_config(device)
        logger.info("DeviceViewSet.assign: device_id=%s assigned %s cameras successfully", device.pk, len(assignments_data))
        return Response({"status": "assigned", "count": len(assignments_data)})


class AnalyticsProfileViewSet(viewsets.ModelViewSet):
    queryset = AnalyticsProfile.objects.all()
    serializer_class = AnalyticsProfileSerializer


class EventViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Event.objects.all().order_by("-ts")
    serializer_class = EventSerializer
    filterset_fields = ["camera_id", "event_type", "cls", "device_id"]

    @action(detail=False, methods=["get"])
    def stats(self, request):
        from django.db.models import Count
        logger.debug("EventViewSet.stats: query_params=%s", dict(request.query_params))
        qs = self.get_queryset()
        camera_id = request.query_params.get("camera_id")
        if camera_id:
            qs = qs.filter(camera_id=camera_id)
        stats = qs.values("event_type").annotate(count=Count("id"))
        return Response(list(stats))

    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Totals, per-class, per-camera and hour-of-day breakdown for a window."""
        try:
            window = detection_analytics.parse_window(request.query_params)
        except detection_analytics.WindowError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(detection_analytics.summary(window, request.query_params))

    @action(detail=False, methods=["get"])
    def timeseries(self, request):
        """Distinct objects per time bucket per class, zero-filled."""
        try:
            window = detection_analytics.parse_window(request.query_params)
        except detection_analytics.WindowError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(detection_analytics.timeseries(window, request.query_params))

    @action(detail=False, methods=["get"])
    def facets(self, request):
        """Distinct cameras and classes seen, for filter dropdowns."""
        qs = Event.objects.all()
        return Response({
            "cameras": sorted(c for c in qs.values_list("camera_id", flat=True).distinct() if c),
            "classes": sorted(c for c in qs.values_list("cls", flat=True).distinct() if c),
        })


class FrameCaptureViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = FrameCapture.objects.all().order_by("-timestamp")
    serializer_class = FrameCaptureSerializer
    filterset_fields = ["camera_id", "cls", "routed"]


class DatasetViewSet(viewsets.ModelViewSet):
    queryset = Dataset.objects.all()
    serializer_class = DatasetSerializer

    @action(detail=True, methods=["get", "post", "delete"])
    def images(self, request, pk=None):
        dataset = self.get_object()
        logger.debug("DatasetViewSet.images: method=%s, dataset_id=%s", request.method, dataset.pk)
        if request.method == "GET":
            images = dataset.images.all()
            return Response(DatasetImageSerializer(images, many=True).data)
        if request.method == "POST":
            data = request.data.copy()
            data["dataset"] = dataset.id
            ser = DatasetImageSerializer(data=data)
            ser.is_valid(raise_exception=True)
            ser.save()
            dataset.image_count = dataset.images.count()
            dataset.save(update_fields=["image_count"])
            logger.info("DatasetViewSet.images: added image to dataset_id=%s, new_count=%s", dataset.pk, dataset.image_count)
            return Response(ser.data, status=201)
        if request.method == "DELETE":
            image_ids = request.data.get("ids", [])
            dataset.images.filter(id__in=image_ids).delete()
            dataset.image_count = dataset.images.count()
            dataset.save(update_fields=["image_count"])
            logger.info("DatasetViewSet.images: deleted images from dataset_id=%s, ids=%s", dataset.pk, image_ids)
            return Response(status=204)

    @action(detail=True, methods=["post"])
    def merge(self, request, pk=None):
        dataset = self.get_object()
        source_ids = request.data.get("source_dataset_ids", [])
        logger.debug("DatasetViewSet.merge: dataset_id=%s, source_ids=%s", dataset.pk, source_ids)
        sources = Dataset.objects.filter(id__in=source_ids)
        all_classes = set(dataset.class_names)
        for src in sources:
            all_classes.update(src.class_names)
        new_class_names = sorted(all_classes)
        logger.info("DatasetViewSet.merge: dataset_id=%s, merged_class_count=%s", dataset.pk, len(new_class_names))
        for src in sources:
            class_map = {src.class_names.index(c): new_class_names.index(c) for c in src.class_names}
            for img in src.images.all():
                remapped = []
                for ann in img.annotations:
                    new_ann = ann.copy()
                    new_ann["class_id"] = class_map.get(ann["class_id"], ann["class_id"])
                    remapped.append(new_ann)
                DatasetImage.objects.create(
                    dataset=dataset,
                    image_path=img.image_path,
                    image_hash=img.image_hash,
                    annotations=remapped,
                    source=img.source,
                )
        dataset.class_names = new_class_names
        dataset.image_count = dataset.images.count()
        dataset.save()
        return Response({"class_names": new_class_names, "image_count": dataset.image_count})

    @action(detail=True, methods=["post"])
    def dedup(self, request, pk=None):
        dataset = self.get_object()
        logger.debug("DatasetViewSet.dedup: dataset_id=%s", dataset.pk)
        seen = set()
        dupes = []
        for img in dataset.images.all():
            if img.image_hash in seen:
                dupes.append(img.id)
            else:
                seen.add(img.image_hash)
        count = len(dupes)
        DatasetImage.objects.filter(id__in=dupes).delete()
        dataset.image_count = dataset.images.count()
        dataset.save(update_fields=["image_count"])
        logger.info("DatasetViewSet.dedup: dataset_id=%s, removed_count=%s, remaining=%s", dataset.pk, count, dataset.image_count)
        return Response({"removed": count, "remaining": dataset.image_count})


class ModelRecordViewSet(viewsets.ModelViewSet):
    queryset = ModelRecord.objects.all()
    serializer_class = ModelRecordListSerializer

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        return Response(ModelRecordSerializer(instance).data)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        active_version_id = request.data.get("active_version")
        logger.debug("ModelRecordViewSet.update: model_id=%s, active_version_id=%s", instance.pk, active_version_id)
        if active_version_id:
            logger.info("ModelRecordViewSet.update: model_id=%s changing active_version from %s to %s", instance.pk, instance.active_version_id, active_version_id)
            instance.active_version_id = active_version_id
            instance.save(update_fields=["active_version"])
            devices = Device.objects.filter(model_record=instance).exclude(
                current_model_version__isnull=False
            )
            for device in devices:
                if device.assignments.exists():
                    push_device_config(device)
            return Response(ModelRecordSerializer(instance).data)
        return super().update(request, *args, **kwargs)

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        model = self.get_object()
        versions = model.versions.all()
        return Response(ModelVersionSerializer(versions, many=True).data)

    @action(detail=True, methods=["post"], url_path="import-base")
    def import_base(self, request, pk=None):
        model_record = self.get_object()
        base_model_name = request.data.get("base_model")
        logger.debug("ModelRecordViewSet.import_base: model_id=%s, base_model_name=%s", model_record.pk, base_model_name)
        base_models_dir = Path("/data/models/base")

        onnx_path = None
        for subdir in base_models_dir.iterdir():
            candidate = subdir / f"{base_model_name}.onnx"
            if candidate.exists():
                onnx_path = str(candidate)
                break

        if not onnx_path:
            logger.error("ModelRecordViewSet.import_base: base model '%s' not found", base_model_name)
            return Response({"error": f"Base model '{base_model_name}' not found"}, status=404)

        next_version = (model_record.versions.count()) + 1
        dest_dir = Path(f"/data/models/trained/{model_record.name}/v{next_version}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / "model.onnx"
        if not dest.exists():
            dest.symlink_to(onnx_path)

        base_meta = get_base_model_metadata(base_model_name)
        mv = ModelVersion.objects.create(
            model=model_record,
            version=next_version,
            onnx_path=str(dest),
            input_dims=base_meta.get("input_dims", [3, 640, 640]),
            num_classes=base_meta.get("num_classes", len(model_record.class_names)),
        )
        if not model_record.active_version:
            model_record.active_version = mv
            model_record.save(update_fields=["active_version"])

        logger.info("ModelRecordViewSet.import_base: model_id=%s, imported base_model='%s' as version=%s", model_record.pk, base_model_name, next_version)
        return Response(ModelVersionSerializer(mv).data, status=201)


class ModelVersionDownloadView(viewsets.ViewSet):
    def retrieve(self, request, model_pk=None, version=None):
        try:
            mv = ModelVersion.objects.get(model_id=model_pk, version=version)
        except ModelVersion.DoesNotExist:
            return Response(status=404)
        path = Path(mv.onnx_path)
        if not path.exists():
            return Response({"error": "File not found"}, status=404)
        return FileResponse(open(path, "rb"), content_type="application/octet-stream")


class EngineFileViewSet(viewsets.ModelViewSet):
    queryset = EngineFile.objects.all()
    serializer_class = EngineFileSerializer
    parser_classes = [MultiPartParser]

    def create(self, request, *args, **kwargs):
        gpu_name = request.data.get("gpu_name")
        model_id = request.data.get("model_id")
        model_version_num = request.data.get("model_version")
        file = request.FILES.get("file")
        logger.debug("EngineFileViewSet.create: gpu_name=%s, model_id=%s, model_version=%s", gpu_name, model_id, model_version_num)

        if not all([gpu_name, model_id, model_version_num, file]):
            logger.warning("EngineFileViewSet.create: missing required fields")
            return Response({"error": "gpu_name, model_id, model_version, and file required"}, status=400)

        try:
            mv = ModelVersion.objects.get(model_id=model_id, version=model_version_num)
        except ModelVersion.DoesNotExist:
            logger.error("EngineFileViewSet.create: ModelVersion not found for model_id=%s, version=%s", model_id, model_version_num)
            return Response({"error": "ModelVersion not found"}, status=404)

        model_name = mv.model.name
        dest_dir = Path(f"/data/engines/{gpu_name}/{model_name}/v{model_version_num}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / file.name
        with open(dest_path, "wb") as f:
            for chunk in file.chunks():
                f.write(chunk)

        engine, created = EngineFile.objects.update_or_create(
            gpu_name=gpu_name,
            model_version=mv,
            defaults={
                "engine_file_path": str(dest_path),
                "file_size_bytes": dest_path.stat().st_size,
                "device_id": request.data.get("device_id", ""),
            },
        )
        logger.info("EngineFileViewSet.create: gpu_name=%s, model_id=%s, created=%s", gpu_name, model_id, created)
        return Response(EngineFileSerializer(engine).data, status=201 if created else 200)

    @action(detail=False, methods=["get"])
    def lookup(self, request):
        gpu_name = request.query_params.get("gpu_name")
        model_id = request.query_params.get("model_id")
        model_version_num = request.query_params.get("model_version")
        logger.debug("EngineFileViewSet.lookup: gpu_name=%s, model_id=%s, model_version=%s", gpu_name, model_id, model_version_num)

        if not all([gpu_name, model_id, model_version_num]):
            return Response({"error": "gpu_name, model_id, model_version required"}, status=400)

        try:
            mv = ModelVersion.objects.get(model_id=model_id, version=model_version_num)
        except ModelVersion.DoesNotExist:
            logger.debug("EngineFileViewSet.lookup: miss - ModelVersion not found")
            return Response(status=404)

        try:
            engine = EngineFile.objects.get(gpu_name=gpu_name, model_version=mv)
        except EngineFile.DoesNotExist:
            logger.debug("EngineFileViewSet.lookup: miss - EngineFile not found for gpu_name=%s", gpu_name)
            return Response(status=404)

        download_url = f"{settings.BACKEND_EXTERNAL_URL}/api/engines/{engine.id}/download/"
        logger.debug("EngineFileViewSet.lookup: hit - engine_id=%s", engine.id)
        return Response({"id": engine.id, "download_url": download_url})

    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        engine = self.get_object()
        path = Path(engine.engine_file_path)
        if not path.exists():
            return Response(status=404)
        return FileResponse(open(path, "rb"), content_type="application/octet-stream")


class TrainingJobViewSet(viewsets.ModelViewSet):
    queryset = TrainingJob.objects.all()
    serializer_class = TrainingJobSerializer
    http_method_names = ["get", "post", "head"]

    def create(self, request, *args, **kwargs):
        ser = TrainingJobCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        logger.debug("TrainingJobViewSet.create: model_id=%s, dataset_ids=%s", data["model_id"], data["dataset_ids"])

        try:
            model = ModelRecord.objects.get(pk=data["model_id"])
        except ModelRecord.DoesNotExist:
            logger.error("TrainingJobViewSet.create: model_id=%s not found", data["model_id"])
            return Response({"error": "Model not found"}, status=404)

        datasets = Dataset.objects.filter(id__in=data["dataset_ids"])
        if datasets.count() != len(data["dataset_ids"]):
            logger.error("TrainingJobViewSet.create: some dataset_ids not found in %s", data["dataset_ids"])
            return Response({"error": "Some datasets not found"}, status=404)

        for ds in datasets:
            if sorted(ds.class_names) != sorted(model.class_names):
                logger.warning("TrainingJobViewSet.create: dataset '%s' class_names mismatch with model", ds.name)
                return Response(
                    {"error": f"Dataset '{ds.name}' class_names don't match model's class_names"},
                    status=400,
                )

        job = TrainingJob.objects.create(
            model=model,
            base_weights_path=data.get("base_weights_path", ""),
            hyperparams=data.get("hyperparams", {}),
        )
        job.datasets.set(datasets)
        logger.info("TrainingJobViewSet.create: created job_id=%s for model_id=%s", job.pk, model.pk)
        return Response(TrainingJobSerializer(job).data, status=201)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        job = self.get_object()
        logger.debug("TrainingJobViewSet.cancel: job_id=%s, current_status=%s", job.pk, job.status)
        if job.status in ("completed", "failed", "cancelled"):
            logger.warning("TrainingJobViewSet.cancel: job_id=%s already finished with status=%s", job.pk, job.status)
            return Response({"error": "Job already finished"}, status=400)
        job.status = "cancelled"
        job.finished_at = timezone.now()
        job.save()
        logger.info("TrainingJobViewSet.cancel: job_id=%s cancelled", job.pk)
        return Response({"status": "cancelled"})

    @action(detail=True, methods=["post"])
    def progress(self, request, pk=None):
        job = self.get_object()
        logger.debug("TrainingJobViewSet.progress: job_id=%s", job.pk)
        job.progress = request.data
        job.save(update_fields=["progress"])
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f"training_{job.id}",
            {"type": "training.progress", "data": request.data},
        )
        return Response({"status": "ok"})


class AlertRuleViewSet(viewsets.ModelViewSet):
    queryset = AlertRule.objects.all()
    serializer_class = AlertRuleSerializer

    @action(detail=True, methods=["get"])
    def triggers(self, request, pk=None):
        rule = self.get_object()
        logger.debug("AlertRuleViewSet.triggers: rule_id=%s", rule.pk)
        triggers = rule.triggers.all().order_by("-triggered_at")[:100]
        return Response(AlertTriggerSerializer(triggers, many=True).data)


class CaptureRouteViewSet(viewsets.ModelViewSet):
    queryset = CaptureRoute.objects.all()
    serializer_class = CaptureRouteSerializer


@api_view(["POST"])
def capture_upload(request):
    """Receive capture files from remote DeepStream devices."""
    full_frame = request.FILES.get("full_frame")
    crop = request.FILES.get("crop")
    metadata = request.data
    logger.debug("capture_upload: metadata_keys=%s", list(metadata.keys()))

    if not full_frame:
        logger.warning("capture_upload: missing full_frame file")
        return Response({"error": "full_frame file required"}, status=400)

    from .services import process_capture
    capture = process_capture(full_frame, crop, metadata)
    logger.info("capture_upload: processed capture_id=%s", capture.pk)
    return Response(FrameCaptureSerializer(capture).data, status=201)


@api_view(["GET"])
def health(request):
    from django.db import connection
    try:
        connection.ensure_connection()
    except Exception:
        logger.error("health: database connection failed")
        return JsonResponse({"status": "unhealthy", "db": "down"}, status=503)
    logger.debug("health: healthy")
    return JsonResponse({"status": "healthy"})


@api_view(["GET"])
def base_models_list(request):
    base_dir = Path("/data/models/base")
    models = []
    if base_dir.exists():
        for subdir in sorted(base_dir.iterdir()):
            if subdir.is_dir():
                for f in sorted(subdir.iterdir()):
                    if f.suffix == ".onnx":
                        models.append({
                            "name": f.stem,
                            "category": subdir.name,
                            "path": str(f),
                        })
    return Response(models)


@api_view(["GET", "POST", "PUT"])
def annotations_view(request, image_id):
    try:
        image = DatasetImage.objects.get(pk=image_id)
    except DatasetImage.DoesNotExist:
        return Response(status=404)

    if request.method == "GET":
        return Response(image.annotations)

    image.annotations = request.data.get("annotations", [])
    image.save(update_fields=["annotations"])
    return Response(image.annotations)


def compute_homography(points):
    if len(points) < 4:
        return None
    src = np.array([[p["pixel_x"], p["pixel_y"]] for p in points], dtype=np.float64)
    dst = np.array([[p["world_x"], p["world_y"]] for p in points], dtype=np.float64)

    n = len(points)
    A = np.zeros((2 * n, 8))
    b = np.zeros(2 * n)
    for i in range(n):
        x, y = src[i]
        X, Y = dst[i]
        A[2 * i] = [x, y, 1, 0, 0, 0, -X * x, -X * y]
        A[2 * i + 1] = [0, 0, 0, x, y, 1, -Y * x, -Y * y]
        b[2 * i] = X
        b[2 * i + 1] = Y

    result, _, _, _ = lstsq(A, b)
    H = np.append(result, 1.0).reshape(3, 3)
    return H.tolist()


def push_config_for_camera(camera):
    logger.debug("push_config_for_camera: camera_id=%s", camera.pk)
    assignments = DeviceCameraAssignment.objects.filter(camera=camera).select_related("device")
    for assignment in assignments:
        push_device_config(assignment.device)


def push_device_config(device):
    logger.debug("push_device_config: device_id=%s, config_version=%s", device.pk, device.config_version)
    config = build_config_payload(device)
    device.config_version += 1
    device.save(update_fields=["config_version"])
    publish_config(device.config_queue, config)
    logger.info("push_device_config: device_id=%s, new_config_version=%s", device.pk, device.config_version)


def get_base_model_metadata(name):
    known = {
        "yolov8n": {"input_dims": [3, 640, 640], "num_classes": 80},
        "yolov8s": {"input_dims": [3, 640, 640], "num_classes": 80},
        "yolov8m": {"input_dims": [3, 640, 640], "num_classes": 80},
        "yolov8l": {"input_dims": [3, 640, 640], "num_classes": 80},
        "yolov8x": {"input_dims": [3, 640, 640], "num_classes": 80},
        "trafficcamnet": {"input_dims": [3, 544, 960], "num_classes": 4},
        "peoplenet": {"input_dims": [3, 544, 960], "num_classes": 3},
    }
    return known.get(name, {"input_dims": [3, 640, 640], "num_classes": 80})


# ─── Test-only endpoints (EVA_TEST_MODE=1) ──────────────────────────────────


def _test_mode_guard():
    if not settings.EVA_TEST_MODE:
        return Response({"error": "test endpoints disabled"}, status=status.HTTP_404_NOT_FOUND)
    return None


@api_view(["DELETE"])
def test_reset(request):
    """Wipe events and alert state so each test module starts clean."""
    if (resp := _test_mode_guard()) is not None:
        return resp
    AlertTrigger.objects.all().delete()
    AlertRule.objects.all().delete()
    Event.objects.all().delete()
    return Response({"status": "reset"})


@api_view(["POST"])
def test_seed(request):
    """Insert demo events. Body: {"end": ISO, "hours": 24, "seed": 7}."""
    if (resp := _test_mode_guard()) is not None:
        return resp
    from django.utils.dateparse import parse_datetime
    from events.management.commands.seed_demo_events import seed

    end = parse_datetime(request.data.get("end", "")) if request.data.get("end") else timezone.now()
    if end is None:
        return Response({"error": "end must be ISO-8601"}, status=status.HTTP_400_BAD_REQUEST)
    n = seed(end, float(request.data.get("hours", 24)), int(request.data.get("seed", 7)))
    return Response({"inserted": n, "end": end.isoformat()})


@api_view(["POST"])
def test_ingest(request):
    """Push one event through the same path the RabbitMQ consumer uses."""
    if (resp := _test_mode_guard()) is not None:
        return resp
    event = persist_event(request.data)
    relay_event(request.data)
    fired = evaluate_alerts(event)
    return Response({"id": event.id, "alerts_fired": [r.id for r in fired]}, status=status.HTTP_201_CREATED)
