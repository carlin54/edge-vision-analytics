"""
Dataset preparation utility for training jobs.
Reads a manifest JSONL file and splits into train/val/test with YOLO directory structure.

Usage:
    python prepare_dataset.py --manifest /path/to/manifest.jsonl --out /data/training_runs/{job_id}

Manifest format (one JSON per line):
    {"image_path": "/data/captures/frames/car_abc.jpg", "label_path": "/data/training_runs/{job_id}/raw/labels/car_abc.txt"}

Output structure:
    {out}/images/train/
    {out}/images/val/
    {out}/labels/train/
    {out}/labels/val/
    {out}/data.yaml (single-class placeholder, overwritten by scheduler with actual class names)
"""

import argparse
import json
import os
import random
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, help="Path to manifest JSONL")
    parser.add_argument("--out", required=True, help="Output directory")
    parser.add_argument("--train-ratio", type=float, default=0.8)
    parser.add_argument("--val-ratio", type=float, default=0.15)
    parser.add_argument("--no-download", action="store_true",
                        help="Skip any download steps (files already local)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    random.seed(args.seed)

    out = Path(args.out)
    for split in ["train", "val", "test"]:
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)

    entries = []
    with open(args.manifest, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            entries.append(json.loads(line))

    random.shuffle(entries)
    n = len(entries)
    train_end = int(n * args.train_ratio)
    val_end = train_end + int(n * args.val_ratio)

    splits = {}
    for i, entry in enumerate(entries):
        if i < train_end:
            split = "train"
        elif i < val_end:
            split = "val"
        else:
            split = "test"
        splits[i] = split

    for i, entry in enumerate(entries):
        split = splits[i]
        img_src = Path(entry["image_path"])
        label_src = Path(entry["label_path"])

        img_name = img_src.name
        label_name = img_name.rsplit(".", 1)[0] + ".txt"

        img_dst = out / "images" / split / img_name
        label_dst = out / "labels" / split / label_name

        # Symlink if local to save space
        if img_src.exists() and not img_dst.exists():
            os.symlink(str(img_src.resolve()), str(img_dst))
        if label_src.exists() and not label_dst.exists():
            shutil.copy2(str(label_src), str(label_dst))

    # Write placeholder data.yaml (overwritten by training scheduler)
    data_yaml = out / "data.yaml"
    data_yaml.write_text(
        f"path: {out}\n"
        f"train: images/train\n"
        f"val: images/val\n"
        f"test: images/test\n"
        f"nc: 1\n"
        f"names: ['object']\n"
    )

    print(f"Dataset prepared: {n} images ({train_end} train, {val_end - train_end} val, {n - val_end} test)")
    print(f"Output: {out}")


if __name__ == "__main__":
    main()
