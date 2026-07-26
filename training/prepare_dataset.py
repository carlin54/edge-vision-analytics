#!/usr/bin/env python3
"""
Prepare a YOLO dataset from a manifest.

Manifest format:
- JSONL (one JSON per line) or a single JSON array.
- Each item must have:
    {
      "image": "https://.../img1.jpg" or "file:///path/to/img1.jpg",
      "label": "https://.../img1.txt" (YOLO txt) or file://...
    }
  Optional: "camera_id", "id", "tag" for your own filtering.

What it does:
- Optionally downloads all images/labels into <out>/raw/{images,labels}.
- Splits into train/val/test by ratio with a fixed seed.
- Creates symlinks into <out>/{train,val,test}/{images,labels}.
- Writes <out>/data.yaml pointing to those folders.
"""

import argparse
import json
import logging
import random
import shutil
from pathlib import Path
from typing import List, Tuple
from urllib.parse import urlparse
from urllib.request import urlopen


def load_manifest(path: Path) -> List[dict]:
    content = path.read_text().strip()
    if not content:
        raise ValueError("Manifest is empty")
    if content.lstrip().startswith("["):
        return json.loads(content)
    # assume JSONL
    return [json.loads(line) for line in content.splitlines() if line.strip()]


def download_file(url: str, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(url) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def split_indices(n: int, train: float, val: float, test: float, seed: int) -> Tuple[List[int], List[int], List[int]]:
    if abs(train + val + test - 1.0) > 1e-6:
        raise ValueError("train+val+test must sum to 1.0")
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    n_train = int(n * train)
    n_val = int(n * val)
    train_idx = idx[:n_train]
    val_idx = idx[n_train : n_train + n_val]
    test_idx = idx[n_train + n_val :]
    return train_idx, val_idx, test_idx


def make_symlink(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    dst.symlink_to(src.resolve())


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    log = logging.getLogger(__name__)

    ap = argparse.ArgumentParser(description="Prepare YOLO dataset from manifest.")
    ap.add_argument("--manifest", required=True, help="Path to manifest (json or jsonl).")
    ap.add_argument("--out", default="data", help="Output dataset root.")
    ap.add_argument("--train", type=float, default=0.7, help="Train fraction.")
    ap.add_argument("--val", type=float, default=0.2, help="Val fraction.")
    ap.add_argument("--test", type=float, default=0.1, help="Test fraction.")
    ap.add_argument("--seed", type=int, default=42, help="Split seed.")
    ap.add_argument("--no-download", action="store_true", help="Assume files are already local; just split/link.")
    ap.add_argument("--class-name", default="head", help="Class name for data.yaml.")
    args = ap.parse_args()

    out_root = Path(args.out)
    raw_images = out_root / "raw" / "images"
    raw_labels = out_root / "raw" / "labels"

    items = load_manifest(Path(args.manifest))
    if not items:
        raise SystemExit("No items in manifest")

    log.info("Loaded %d items from manifest", len(items))

    for i, item in enumerate(items):
        img_url = item["image"]
        lbl_url = item["label"]
        img_name = Path(urlparse(img_url).path).name
        lbl_name = Path(urlparse(lbl_url).path).name
        if not args.no_download:
            download_file(img_url, raw_images / img_name)
            download_file(lbl_url, raw_labels / lbl_name)
        else:
            # Validate existence
            if not (raw_images / img_name).exists():
                raise SystemExit(f"Missing image locally: {raw_images / img_name}")
            if not (raw_labels / lbl_name).exists():
                raise SystemExit(f"Missing label locally: {raw_labels / lbl_name}")
        if (i + 1) % 50 == 0:
            log.info("Processed %d/%d", i + 1, len(items))

    train_idx, val_idx, test_idx = split_indices(len(items), args.train, args.val, args.test, args.seed)
    splits = [("train", train_idx), ("val", val_idx), ("test", test_idx)]

    for split_name, split_ids in splits:
        for idx in split_ids:
            img_url = items[idx]["image"]
            lbl_url = items[idx]["label"]
            img_name = Path(urlparse(img_url).path).name
            lbl_name = Path(urlparse(lbl_url).path).name
            make_symlink(raw_images / img_name, out_root / split_name / "images" / img_name)
            make_symlink(raw_labels / lbl_name, out_root / split_name / "labels" / lbl_name)
        log.info("%s: %d", split_name, len(split_ids))

    # Write data.yaml pointing to split folders
    data_yaml = f"""train: {out_root/'train/images'}
val: {out_root/'val/images'}
test: {out_root/'test/images'}

names:
  0: {args.class_name}
"""
    (out_root / "data.yaml").write_text(data_yaml)
    log.info("Wrote %s", out_root / "data.yaml")
    log.info("Done.")


if __name__ == "__main__":
    main()

