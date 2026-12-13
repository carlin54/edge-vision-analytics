#!/usr/bin/env python3
"""Fine-tune a small YOLO detector on rabbit / car / cat / dog, evaluate it on
the held-out Open Images test split, export ONNX, and write a metrics report.

Everything the README quotes comes from ``<run>/report.json`` written here, so
numbers in docs can always be traced back to a run.

Usage (CPU-friendly defaults):
    python train.py --data data/oi4/data.yaml --model yolo11n.pt \
        --epochs 30 --imgsz 416 --name oi4-yolo11n-416

On a GPU, raise --imgsz to 640 and --epochs to 100+.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path


def summarise_val(metrics, names) -> dict:
    """Turn an ultralytics DetMetrics into plain JSON."""
    box = metrics.box
    per_class = {}
    for i, cls_idx in enumerate(box.ap_class_index):
        name = names[int(cls_idx)]
        per_class[name] = {
            "precision": round(float(box.p[i]), 4),
            "recall": round(float(box.r[i]), 4),
            "mAP50": round(float(box.ap50[i]), 4),
            "mAP50_95": round(float(box.ap[i]), 4),
        }
    return {
        "precision": round(float(box.mp), 4),
        "recall": round(float(box.mr), 4),
        "mAP50": round(float(box.map50), 4),
        "mAP50_95": round(float(box.map), 4),
        "per_class": per_class,
    }


def benchmark_onnx(onnx_path: Path, imgsz: int, runs: int = 50) -> dict:
    """Median single-image latency on this machine's CPU with onnxruntime."""
    import numpy as np
    import onnxruntime as ort

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    x = np.random.rand(1, 3, imgsz, imgsz).astype(np.float32)
    for _ in range(5):
        sess.run(None, {inp: x})
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        sess.run(None, {inp: x})
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    return {"median_ms": round(times[len(times) // 2], 2), "p90_ms": round(times[int(len(times) * 0.9)], 2),
            "runs": runs, "cpu": platform.processor() or platform.machine()}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True)
    p.add_argument("--model", default="yolo11n.pt", help="Pretrained COCO weights to fine-tune from")
    p.add_argument("--epochs", type=int, default=30)
    p.add_argument("--imgsz", type=int, default=416)
    p.add_argument("--batch", type=int, default=16)
    p.add_argument("--device", default="cpu")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--project", default="runs")
    p.add_argument("--name", default="oi4-yolo11n")
    p.add_argument("--patience", type=int, default=10)
    p.add_argument("--fraction", type=float, default=1.0, help="Use a fraction of train for smoke runs")
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args(argv)

    from ultralytics import YOLO

    t0 = time.time()
    model = YOLO(args.model)
    model.train(
        data=args.data, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch, device=args.device,
        workers=args.workers, project=args.project, name=args.name, exist_ok=True, patience=args.patience,
        fraction=args.fraction, seed=args.seed, deterministic=True, plots=True,
    )
    train_minutes = (time.time() - t0) / 60

    # Ultralytics >= 8.4 nests a relative --project under runs/<task>/, so ask
    # the trainer where it actually saved instead of guessing.
    run_dir = Path(model.trainer.save_dir)
    best = run_dir / "weights" / "best.pt"
    trained = YOLO(str(best))
    names = trained.names

    val = summarise_val(trained.val(data=args.data, split="val", imgsz=args.imgsz, device=args.device,
                                    plots=False, verbose=False), names)
    test = summarise_val(trained.val(data=args.data, split="test", imgsz=args.imgsz, device=args.device,
                                     plots=False, verbose=False, project=str(run_dir.parent),
                                     name=f"{run_dir.name}-test", exist_ok=True), names)

    onnx_path = Path(trained.export(format="onnx", imgsz=args.imgsz, simplify=True, dynamic=False))
    latency = benchmark_onnx(onnx_path, args.imgsz)

    report = {
        "run": args.name,
        "base_weights": args.model,
        "epochs_requested": args.epochs,
        "imgsz": args.imgsz,
        "batch": args.batch,
        "device": args.device,
        "train_minutes": round(train_minutes, 1),
        "classes": [names[i] for i in sorted(names)],
        "val": val,
        "test": test,
        "onnx": {"path": str(onnx_path), "size_mb": round(onnx_path.stat().st_size / 1e6, 2),
                 "cpu_latency": latency},
    }
    card = Path(args.data).parent / "dataset_card.json"
    if card.exists():
        report["dataset"] = json.loads(card.read_text())
    (run_dir / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
