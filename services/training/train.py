"""
Training container entrypoint.
Wraps ultralytics YOLO training, posts progress to backend, exports ONNX.
"""
import json
import logging
import os
import sys
from pathlib import Path

import requests
from ultralytics import YOLO
from ultralytics.utils.callbacks import default_callbacks

LOG_LEVEL = os.environ.get("LOG_LEVEL", "DEBUG").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.DEBUG),
    format="[%(asctime)s] [%(levelname)s] [training] [%(funcName)s:%(lineno)d] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def post_progress(backend_url, job_id, data):
    try:
        requests.post(
            f"{backend_url}/api/training-jobs/{job_id}/progress/",
            json=data,
            timeout=5,
        )
        logger.debug("Posted progress to backend: epoch %s/%s", data.get("epoch"), data.get("total_epochs"))
    except Exception as exc:
        logger.warning("Failed to post progress: %s", exc)


def write_progress_file(run_dir, data):
    progress_path = Path(run_dir) / "progress.json"
    progress_path.write_text(json.dumps(data))


def main():
    data_yaml = os.environ.get("DATA_YAML")
    base_weights = os.environ.get("BASE_WEIGHTS", "yolov8m.pt")
    epochs = int(os.environ.get("EPOCHS", "50"))
    batch_size = int(os.environ.get("BATCH_SIZE", "16"))
    img_size = int(os.environ.get("IMG_SIZE", "640"))
    lr = float(os.environ.get("LR", "0.01"))
    job_id = os.environ.get("JOB_ID")
    backend_url = os.environ.get("BACKEND_URL", "http://django:8000")

    if not data_yaml:
        logger.error("DATA_YAML not set")
        sys.exit(1)
    if not job_id:
        logger.error("JOB_ID not set")
        sys.exit(1)

    logger.debug("Config: epochs=%d, batch_size=%d, img_size=%d, lr=%f, base_weights=%s",
                 epochs, batch_size, img_size, lr, base_weights)

    run_dir = f"/data/training_runs/{job_id}"
    Path(run_dir).mkdir(parents=True, exist_ok=True)

    logger.debug("Loading model from weights: %s", base_weights)
    model = YOLO(base_weights)
    logger.debug("Model loaded successfully")

    def on_train_epoch_end(trainer):
        epoch = trainer.epoch + 1
        metrics = trainer.metrics or {}
        progress = {
            "epoch": epoch,
            "total_epochs": epochs,
            "loss": float(trainer.loss) if trainer.loss is not None else None,
            "mAP50": metrics.get("metrics/mAP50(B)", None),
            "mAP50_95": metrics.get("metrics/mAP50-95(B)", None),
            "precision": metrics.get("metrics/precision(B)", None),
            "recall": metrics.get("metrics/recall(B)", None),
        }
        logger.debug("Epoch %d/%d completed - loss: %s, mAP50: %s",
                     epoch, epochs, progress["loss"], progress["mAP50"])
        post_progress(backend_url, job_id, progress)
        write_progress_file(run_dir, progress)

    model.add_callback("on_train_epoch_end", on_train_epoch_end)

    results = model.train(
        data=data_yaml,
        epochs=epochs,
        batch=batch_size,
        imgsz=img_size,
        lr0=lr,
        project=run_dir,
        name="train",
        exist_ok=True,
    )

    best_pt = Path(run_dir) / "train" / "weights" / "best.pt"
    weights_dir = Path(run_dir) / "weights"
    weights_dir.mkdir(parents=True, exist_ok=True)

    logger.debug("Starting ONNX export from %s", best_pt)
    export_model = YOLO(str(best_pt))
    export_model.export(format="onnx", imgsz=img_size)
    logger.debug("ONNX export completed")

    onnx_path = best_pt.with_suffix(".onnx")
    if onnx_path.exists():
        onnx_path.rename(weights_dir / "best.onnx")

    final_metrics = {}
    if results:
        final_metrics = {
            "mAP50": float(results.results_dict.get("metrics/mAP50(B)", 0)),
            "mAP50_95": float(results.results_dict.get("metrics/mAP50-95(B)", 0)),
            "precision": float(results.results_dict.get("metrics/precision(B)", 0)),
            "recall": float(results.results_dict.get("metrics/recall(B)", 0)),
        }

    results_path = Path(run_dir) / "results.json"
    results_path.write_text(json.dumps(final_metrics, indent=2))
    logger.debug("Results file written to %s", results_path)

    logger.info("Training complete. Results: %s", final_metrics)


if __name__ == "__main__":
    main()
