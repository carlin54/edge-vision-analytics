import hashlib
import json
import logging
import uuid
from pathlib import Path

import pika
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


def get_amqp_connection():
    logger.debug("get_amqp_connection: host=%s, port=%s", settings.RABBITMQ_HOST, settings.RABBITMQ_PORT)
    credentials = pika.PlainCredentials(settings.RABBITMQ_USER, settings.RABBITMQ_PASSWORD)
    params = pika.ConnectionParameters(
        host=settings.RABBITMQ_HOST,
        port=settings.RABBITMQ_PORT,
        credentials=credentials,
        heartbeat=30,
    )
    connection = pika.BlockingConnection(params)
    logger.debug("get_amqp_connection: connection established successfully")
    return connection


def publish_config(queue_name, config):
    payload = json.dumps(config)
    logger.debug("publish_config: queue_name=%s, payload_length=%s", queue_name, len(payload))
    connection = get_amqp_connection()
    channel = connection.channel()
    channel.queue_declare(queue=queue_name, durable=True)
    channel.basic_publish(
        exchange="",
        routing_key=queue_name,
        body=payload,
        properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
    )
    connection.close()


def build_config_payload(device):
    from .models import DeviceCameraAssignment

    version = device.current_model_version or (device.model_record.active_version if device.model_record else None)
    logger.debug("build_config_payload: device_id=%s, model_version_resolved=%s", device.device_id, version)

    cameras = []
    for assignment in DeviceCameraAssignment.objects.filter(device=device, enabled=True).select_related(
        "camera", "analytics_profile"
    ):
        cam = assignment.camera
        analytics_config = assignment.analytics_profile.config if assignment.analytics_profile else {}
        analytics_list = analytics_config.get("analytics", [])

        if cam.calibration.get("homography_matrix"):
            for item in analytics_list:
                if item.get("type") == "speed_estimation":
                    item["homography_matrix"] = cam.calibration["homography_matrix"]

        cameras.append({
            "uri": cam.rtsp_uri,
            "camera_id": cam.camera_id,
            "width": cam.width,
            "height": cam.height,
            "analytics": analytics_list,
        })

    model_url = ""
    model_meta = {}
    model_id = None
    model_version_num = None
    if version:
        model_id = version.model_id
        model_version_num = version.version
        model_url = f"{settings.BACKEND_EXTERNAL_URL}/api/models/{model_id}/versions/{version.version}/download/"
        model_meta = {
            "input_dims": version.input_dims,
            "num_classes": version.num_classes,
            "class_names": device.model_record.class_names if device.model_record else [],
        }

    logger.debug("build_config_payload: device_id=%s, camera_count=%s", device.device_id, len(cameras))
    return {
        "schema_version": 1,
        "config_version": device.config_version + 1,
        "backend_url": settings.BACKEND_EXTERNAL_URL,
        "model_url": model_url,
        "model_id": model_id,
        "model_version": model_version_num,
        "model_meta": model_meta,
        "inference_mode": device.inference_mode,
        "triton_url": device.triton_url,
        "cameras": cameras,
        "rtsp_output": device.rtsp_output_config or {"enabled": False},
        "capture_config": device.capture_config or {"enabled": False},
    }


def process_capture(full_frame_file, crop_file, metadata):
    from .models import Camera, CaptureRoute, Dataset, DatasetImage, FrameCapture

    cls = metadata.get("class", metadata.get("cls", ""))
    device_id = metadata.get("device_id", "")
    camera_id = metadata.get("camera_id", "")
    tracker_id = metadata.get("tracker_id", "")
    confidence = float(metadata.get("confidence", 0))
    logger.debug("process_capture: camera_id=%s, cls=%s, device_id=%s, confidence=%s", camera_id, cls, device_id, confidence)
    timestamp = metadata.get("timestamp", timezone.now().isoformat())
    all_bboxes = metadata.get("all_bboxes", [])

    uid = uuid.uuid4().hex[:8]
    frame_filename = f"{cls}_{uid}.jpg"
    crop_filename = f"{cls}_{uid}_crop.jpg"

    frames_dir = Path("/data/captures/frames")
    crops_dir = Path("/data/captures/crops")
    frames_dir.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)

    frame_path = frames_dir / frame_filename
    with open(frame_path, "wb") as f:
        for chunk in full_frame_file.chunks():
            f.write(chunk)

    crop_path_str = ""
    if crop_file:
        crop_path = crops_dir / crop_filename
        with open(crop_path, "wb") as f:
            for chunk in crop_file.chunks():
                f.write(chunk)
        crop_path_str = f"captures/crops/{crop_filename}"

    capture = FrameCapture.objects.create(
        device_id=device_id,
        camera_id=camera_id,
        timestamp=timestamp,
        full_frame_path=f"captures/frames/{frame_filename}",
        crop_path=crop_path_str,
        cls=cls,
        tracker_id=tracker_id,
        confidence=confidence,
        all_bboxes=all_bboxes,
    )

    route_capture_to_dataset(capture)
    return capture


def route_capture_to_dataset(capture):
    from .models import Camera, CaptureRoute, Dataset, DatasetImage

    logger.debug("route_capture_to_dataset: starting routing for capture_id=%s, camera_id=%s, cls=%s", capture.id, capture.camera_id, capture.cls)
    routes = CaptureRoute.objects.filter(enabled=True).select_related("target_dataset")
    target_dataset = None

    for route in routes:
        if route.camera_id and route.camera.camera_id != capture.camera_id:
            logger.debug("route_capture_to_dataset: route_id=%s skipped, camera_id mismatch", route.id)
            continue
        if route.class_filter and route.class_filter != capture.cls:
            logger.debug("route_capture_to_dataset: route_id=%s skipped, class_filter mismatch", route.id)
            continue
        if capture.cls not in route.target_dataset.class_names:
            logger.debug("route_capture_to_dataset: route_id=%s skipped, cls not in target_dataset class_names", route.id)
            continue
        logger.debug("route_capture_to_dataset: route_id=%s matched, target_dataset_id=%s", route.id, route.target_dataset.id)
        target_dataset = route.target_dataset
        break

    if not target_dataset and capture.device_id:
        logger.debug("route_capture_to_dataset: no route matched, falling back to device capture_config for device_id=%s", capture.device_id)
        from .models import Device
        try:
            device = Device.objects.get(device_id=capture.device_id)
            target_dataset_id = (device.capture_config or {}).get("target_dataset_id")
            if target_dataset_id:
                target_dataset = Dataset.objects.filter(id=target_dataset_id).first()
                logger.debug("route_capture_to_dataset: device fallback resolved target_dataset_id=%s", target_dataset_id)
        except Device.DoesNotExist:
            logger.debug("route_capture_to_dataset: device_id=%s does not exist", capture.device_id)

    if not target_dataset:
        logger.debug("route_capture_to_dataset: no target dataset found, skipping")
        return

    if capture.cls not in target_dataset.class_names:
        logger.debug("route_capture_to_dataset: cls=%s not in target_dataset class_names, skipping", capture.cls)
        return

    image_hash = compute_file_hash(Path("/data") / capture.full_frame_path)
    if DatasetImage.objects.filter(dataset=target_dataset, image_hash=image_hash).exists():
        logger.debug("route_capture_to_dataset: duplicate detected, image_hash=%s already exists in dataset_id=%s", image_hash, target_dataset.id)
        capture.routed = True
        capture.save(update_fields=["routed"])
        return

    camera = Camera.objects.filter(camera_id=capture.camera_id).first()
    width = camera.width if camera else 1920
    height = camera.height if camera else 1080

    annotations = []
    class_id = target_dataset.class_names.index(capture.cls)
    for bbox_item in capture.all_bboxes:
        box = bbox_item.get("bbox", [])
        if len(box) == 4:
            x1, y1, x2, y2 = box
            x_center = ((x1 + x2) / 2) / width
            y_center = ((y1 + y2) / 2) / height
            w = (x2 - x1) / width
            h = (y2 - y1) / height
            cls_name = bbox_item.get("class", capture.cls)
            if cls_name in target_dataset.class_names:
                cid = target_dataset.class_names.index(cls_name)
            else:
                continue
            annotations.append({
                "bbox": [x_center, y_center, w, h],
                "class_id": cid,
            })

    DatasetImage.objects.create(
        dataset=target_dataset,
        image_path=capture.full_frame_path,
        image_hash=image_hash,
        annotations=annotations,
        source="capture",
    )
    target_dataset.image_count = target_dataset.images.count()
    target_dataset.save(update_fields=["image_count"])

    capture.dataset = target_dataset
    capture.routed = True
    capture.save(update_fields=["dataset", "routed"])
    logger.debug("route_capture_to_dataset: capture_id=%s routed to dataset_id=%s", capture.id, target_dataset.id)


def compute_file_hash(path):
    logger.debug("compute_file_hash: path=%s", path)
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
