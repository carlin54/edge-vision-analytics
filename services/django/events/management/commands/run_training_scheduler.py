import json
import logging
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import docker
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from events.models import DatasetImage, ModelRecord, ModelVersion, TrainingJob

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Training scheduler: polls for queued jobs, manages training containers."

    def handle(self, *args, **options):
        self.running = True
        self.docker_client = docker.from_env()
        self.current_container = None

        def shutdown(_sig=None, _frame=None):
            self.running = False
            if self.current_container:
                try:
                    self.current_container.stop(timeout=10)
                    self.current_container.remove()
                except Exception:
                    pass
            sys.exit(0)

        signal.signal(signal.SIGINT, shutdown)
        signal.signal(signal.SIGTERM, shutdown)

        logger.info("Training scheduler started")

        while self.running:
            job = TrainingJob.objects.filter(status="queued").order_by("created_at").first()
            if job:
                logger.info("Job picked up: job_id=%s, model=%s", job.id, job.model)
                self._run_job(job)
            else:
                time.sleep(5)

    def _run_job(self, job):
        try:
            job.status = "preparing"
            job.started_at = timezone.now()
            job.save(update_fields=["status", "started_at"])
            logger.debug("Job %s status transition: queued -> preparing", job.id)

            run_dir = Path(f"/data/training_runs/{job.id}")
            self._prepare_dataset(job, run_dir)

            job.status = "running"
            job.save(update_fields=["status"])
            logger.debug("Job %s status transition: preparing -> running", job.id)

            self._start_container(job, run_dir)
            self._monitor_container(job, run_dir)

        except Exception as exc:
            logger.error("Job %s failed: %s", job.id, exc, exc_info=True)
            job.status = "failed"
            job.finished_at = timezone.now()
            job.save(update_fields=["status", "finished_at"])

    def _prepare_dataset(self, job, run_dir):
        raw_images = run_dir / "raw" / "images"
        raw_labels = run_dir / "raw" / "labels"
        raw_images.mkdir(parents=True, exist_ok=True)
        raw_labels.mkdir(parents=True, exist_ok=True)

        manifest_entries = []
        image_count = 0

        for dataset in job.datasets.all():
            for img in dataset.images.all():
                src_image = Path("/data") / img.image_path
                if not src_image.exists():
                    continue

                image_count += 1
                img_name = src_image.name
                dest_img = raw_images / img_name
                if not dest_img.exists():
                    dest_img.symlink_to(src_image.resolve())

                label_name = src_image.stem + ".txt"
                label_path = raw_labels / label_name
                with open(label_path, "w") as f:
                    for ann in img.annotations:
                        class_id = ann.get("class_id", 0)
                        bbox = ann.get("bbox", [0, 0, 0, 0])
                        f.write(f"{class_id} {bbox[0]} {bbox[1]} {bbox[2]} {bbox[3]}\n")

                manifest_entries.append({
                    "image": f"file://{dest_img.resolve()}",
                    "label": f"file://{label_path.resolve()}",
                })

        logger.debug(
            "Dataset prepared for job %s: image_count=%s, manifest_entries=%s",
            job.id,
            image_count,
            len(manifest_entries),
        )

        manifest_path = run_dir / "manifest.jsonl"
        with open(manifest_path, "w") as f:
            for entry in manifest_entries:
                f.write(json.dumps(entry) + "\n")

        subprocess.run(
            [
                "python", "/app/../../../training/prepare_dataset.py",
                "--manifest", str(manifest_path),
                "--out", str(run_dir),
                "--no-download",
            ],
            check=True,
            cwd=str(run_dir),
        )

        class_names = job.model.class_names
        data_yaml_content = f"train: {run_dir / 'train/images'}\n"
        data_yaml_content += f"val: {run_dir / 'val/images'}\n"
        data_yaml_content += f"test: {run_dir / 'test/images'}\n\n"
        data_yaml_content += "names:\n"
        for i, name in enumerate(class_names):
            data_yaml_content += f"  {i}: {name}\n"

        (run_dir / "data.yaml").write_text(data_yaml_content)

    def _start_container(self, job, run_dir):
        hyperparams = job.hyperparams or {}
        env = {
            "DATA_YAML": str(run_dir / "data.yaml"),
            "BASE_WEIGHTS": job.base_weights_path or "yolov8m.pt",
            "EPOCHS": str(hyperparams.get("epochs", 50)),
            "BATCH_SIZE": str(hyperparams.get("batch_size", 16)),
            "IMG_SIZE": str(hyperparams.get("img_size", 640)),
            "LR": str(hyperparams.get("lr", 0.01)),
            "JOB_ID": str(job.id),
            "BACKEND_URL": settings.BACKEND_EXTERNAL_URL,
        }

        container = self.docker_client.containers.run(
            "edge-vision-analytics-training:latest",
            environment=env,
            volumes={"/data": {"bind": "/data", "mode": "rw"}},
            network="training-net",
            detach=True,
            remove=False,
            runtime="nvidia" if self._has_nvidia_runtime() else None,
            device_requests=[docker.types.DeviceRequest(count=-1, capabilities=[["gpu"]])]
            if self._has_nvidia_runtime() else None,
        )

        job.container_id = container.id
        job.save(update_fields=["container_id"])
        self.current_container = container
        logger.info("Container started: container_id=%s, env=%s", container.id, env)

    def _monitor_container(self, job, run_dir):
        container = self.current_container
        progress_path = run_dir / "progress.json"

        while self.running:
            job.refresh_from_db()
            if job.status == "cancelled":
                logger.info("Job %s cancelled, stopping container", job.id)
                try:
                    container.stop(timeout=10)
                    container.remove()
                except Exception:
                    pass
                self.current_container = None
                return

            try:
                container.reload()
                status = container.status
            except Exception:
                status = "exited"

            logger.debug(
                "Container status check: job_id=%s, container_status=%s",
                job.id,
                status,
            )

            if progress_path.exists():
                try:
                    progress = json.loads(progress_path.read_text())
                    job.progress = progress
                    job.save(update_fields=["progress"])
                except Exception:
                    pass

            if status == "exited":
                exit_code = container.attrs.get("State", {}).get("ExitCode", -1)
                try:
                    container.remove()
                except Exception:
                    pass
                self.current_container = None

                if exit_code == 0:
                    self._on_success(job, run_dir)
                else:
                    logs = ""
                    try:
                        logs = container.logs(tail=50).decode("utf-8", errors="replace")
                    except Exception:
                        pass
                    logger.error(
                        "Job %s container exited with code %s: %s",
                        job.id,
                        exit_code,
                        logs[-500:],
                        exc_info=True,
                    )
                    job.status = "failed"
                    job.progress = {**(job.progress or {}), "error": logs[-2000:]}
                    job.finished_at = timezone.now()
                    job.save(update_fields=["status", "progress", "finished_at"])
                return

            time.sleep(5)

    def _on_success(self, job, run_dir):
        results_path = run_dir / "results.json"
        metrics = {}
        if results_path.exists():
            metrics = json.loads(results_path.read_text())

        onnx_src = run_dir / "weights" / "best.onnx"
        model_record = job.model
        next_version = (model_record.versions.count()) + 1

        dest_dir = Path(f"/data/models/trained/{model_record.name}/v{next_version}")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_onnx = dest_dir / "model.onnx"

        if onnx_src.exists():
            onnx_src.rename(dest_onnx)

        mv = ModelVersion.objects.create(
            model=model_record,
            version=next_version,
            onnx_path=str(dest_onnx),
            input_dims=job.hyperparams.get("input_dims", [3, 640, 640]),
            num_classes=len(model_record.class_names),
            metrics=metrics,
        )

        job.status = "completed"
        job.finished_at = timezone.now()
        job.progress = {**(job.progress or {}), "final_metrics": metrics}
        job.save(update_fields=["status", "finished_at", "progress"])

        logger.info(
            "Job %s completed: model_version=%s, metrics=%s",
            job.id,
            mv,
            metrics,
        )

    def _has_nvidia_runtime(self):
        try:
            info = self.docker_client.info()
            runtimes = info.get("Runtimes", {})
            return "nvidia" in runtimes
        except Exception:
            return False
