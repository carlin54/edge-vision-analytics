#!/usr/bin/env python3
"""Build a YOLO dataset of rabbits, cars, cats and dogs from Open Images V7.

Why Open Images and not COCO: COCO has car/cat/dog but no rabbit class. Open
Images has all four with human-drawn boxes, so one source keeps the label
conventions consistent.

Splits come straight from Open Images (train -> train, validation -> val,
test -> test), so the val/test numbers are on images the model never saw and
were never used to pick samples.

Usage:
    python download_openimages.py --out data/oi4 --train-per-class 600 \
        --val-per-class 120 --test-per-class 120

The output folder holds ``images/{train,val,test}``, ``labels/{...}``,
``data.yaml`` and ``dataset_card.json`` (exact counts and the seed).
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from evapipe.openimages import (
    BBOX_CSV_URLS,
    CLASS_NAMES,
    IMAGE_URL,
    class_histogram,
    group_rows,
    iter_target_rows,
    sample_per_class,
    to_yolo_lines,
)

log = logging.getLogger("download_openimages")
SPLIT_DIRS = {"train": "train", "validation": "val", "test": "test"}


def load_annotations(split: str, cache_dir: Path):
    """Stream the split's bbox CSV, keeping only our four classes.

    The filtered rows are cached as JSON so re-runs don't re-stream 2 GB.
    """
    cache = cache_dir / f"{split}-filtered.json"
    if cache.exists():
        rows = json.loads(cache.read_text())
    else:
        url = BBOX_CSV_URLS[split]
        log.info("Streaming %s (this is large for train; it is filtered on the fly)", url)
        t0 = time.time()
        with urllib.request.urlopen(url, timeout=120) as resp:
            text = io.TextIOWrapper(resp, encoding="utf-8")
            rows = list(iter_target_rows(text))
        log.info("  %d matching boxes in %.0fs", len(rows), time.time() - t0)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows))
    return group_rows(rows)


def fetch_image(split: str, image_id: str, dest: Path, max_side: int, retries: int = 3) -> bool:
    if dest.exists():
        return True
    from PIL import Image

    url = IMAGE_URL.format(split=split, image_id=image_id)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                data = resp.read()
            img = Image.open(io.BytesIO(data)).convert("RGB")
            img.thumbnail((max_side, max_side))
            dest.parent.mkdir(parents=True, exist_ok=True)
            img.save(dest, quality=90)
            return True
        except Exception as exc:  # network flake or a missing image
            if attempt == retries - 1:
                log.warning("Failed %s: %s", url, exc)
            time.sleep(1 + attempt)
    return False


def build_split(split: str, per_class: int, out: Path, cache: Path, seed: int, max_side: int,
                workers: int, allow_depictions: bool) -> dict:
    images = load_annotations(split, cache)
    chosen = sample_per_class(images, per_class, seed=seed, allow_depictions=allow_depictions)
    sub = SPLIT_DIRS[split]
    log.info("%s: %d candidate images, %d sampled", split, len(images), len(chosen))

    ok = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(fetch_image, split, rec.image_id, out / "images" / sub / f"{rec.image_id}.jpg", max_side): rec
            for rec in chosen
        }
        for i, fut in enumerate(as_completed(futures), 1):
            rec = futures[fut]
            if fut.result():
                label = out / "labels" / sub / f"{rec.image_id}.txt"
                label.parent.mkdir(parents=True, exist_ok=True)
                label.write_text("\n".join(to_yolo_lines(rec)) + "\n")
                ok.append(rec)
            if i % 200 == 0:
                log.info("  %s: %d/%d", split, i, len(chosen))
    return {"images": len(ok), "per_class": class_histogram(ok)}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path("data/oi4"))
    p.add_argument("--cache", type=Path, default=Path("data/cache"))
    p.add_argument("--train-per-class", type=int, default=600)
    p.add_argument("--val-per-class", type=int, default=120)
    p.add_argument("--test-per-class", type=int, default=120)
    p.add_argument("--max-side", type=int, default=640, help="Downscale so the long side is at most this")
    p.add_argument("--workers", type=int, default=32)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--allow-depictions", action="store_true", help="Keep drawings/toys/cartoons")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    card = {"source": "Open Images V7 (boxes from V6/V5 CSVs)", "classes": CLASS_NAMES, "seed": args.seed,
            "allow_depictions": args.allow_depictions, "max_side": args.max_side, "splits": {}}
    for split, n in (("validation", args.val_per_class), ("test", args.test_per_class),
                     ("train", args.train_per_class)):
        if n > 0:
            card["splits"][SPLIT_DIRS[split]] = build_split(
                split, n, args.out, args.cache, args.seed, args.max_side, args.workers, args.allow_depictions)

    out = args.out.resolve()
    (args.out / "data.yaml").write_text(
        f"path: {out}\ntrain: images/train\nval: images/val\ntest: images/test\n"
        f"names:\n" + "".join(f"  {i}: {n}\n" for i, n in enumerate(CLASS_NAMES))
    )
    (args.out / "dataset_card.json").write_text(json.dumps(card, indent=2))
    log.info("Done: %s", json.dumps(card["splits"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
