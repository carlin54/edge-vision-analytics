#!/usr/bin/env python3
"""Build a short demo video for the CPU edge node from Open Images *test* images.

The model never trained on these images (test split). Each image is shown
for a few seconds with a slow zoom so the tracker sees a persistent object,
which produces enter/exit events like a real camera would. Writes the video
plus an ATTRIBUTION.md crediting every photo (all CC BY 2.0).

    python make_demo_clip.py --data data/oi4 --meta test-images-with-rotation.csv --out ../media
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

import cv2
import numpy as np

from evapipe.openimages import CLASS_NAMES

W, H, FPS = 640, 360, 15


def pick(data: Path, per_class: int, seed: int, min_area: float):
    labels = sorted((data / "labels" / "test").glob("*.txt"))
    rng = random.Random(seed)
    rng.shuffle(labels)
    chosen = {c: [] for c in CLASS_NAMES}
    for lab in labels:
        rows = [l.split() for l in lab.read_text().splitlines() if l.strip()]
        if len(rows) != 1:  # one clear subject per shot keeps the demo legible
            continue
        cls = CLASS_NAMES[int(rows[0][0])]
        w, h = float(rows[0][3]), float(rows[0][4])
        if w * h < min_area or len(chosen[cls]) >= per_class:
            continue
        chosen[cls].append(lab.stem)
    order = [i for group in zip(*chosen.values()) for i in group]  # interleave classes
    return order


def fit(img, scale):
    """Cover-fit into W x H, zoomed by ``scale`` around the centre."""
    h, w = img.shape[:2]
    s = max(W / w, H / h) * scale
    r = cv2.resize(img, (int(w * s) + 1, int(h * s) + 1), interpolation=cv2.INTER_AREA)
    y0, x0 = (r.shape[0] - H) // 2, (r.shape[1] - W) // 2
    return r[y0:y0 + H, x0:x0 + W]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", type=Path, default=Path("data/oi4"))
    p.add_argument("--meta", type=Path, required=True, help="Open Images test-images-with-rotation.csv")
    p.add_argument("--out", type=Path, default=Path("../media"))
    p.add_argument("--per-class", type=int, default=3)
    p.add_argument("--seconds", type=float, default=3.0)
    p.add_argument("--gap", type=float, default=1.0, help="Seconds of empty frame between shots")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--min-area", type=float, default=0.12)
    args = p.parse_args(argv)

    ids = pick(args.data, args.per_class, args.seed, args.min_area)
    meta = {}
    with open(args.meta, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["ImageID"] in ids:
                meta[row["ImageID"]] = row
    args.out.mkdir(parents=True, exist_ok=True)
    video = args.out / "demo.mp4"
    vw = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    blank = np.full((H, W, 3), 40, np.uint8)
    n = int(args.seconds * FPS)
    shots = []
    for image_id in ids:
        img = cv2.imread(str(args.data / "images" / "test" / f"{image_id}.jpg"))
        cls = CLASS_NAMES[int((args.data / "labels" / "test" / f"{image_id}.txt").read_text().split()[0])]
        for i in range(n):
            vw.write(fit(img, 1.0 + 0.08 * i / n))
        for _ in range(int(args.gap * FPS)):
            vw.write(blank)
        shots.append({"image_id": image_id, "class": cls})
    vw.release()

    lines = ["# Demo clip attribution", "",
             f"`{video.name}` is a slideshow of {len(ids)} photos from the Open Images V7 **test** split "
             "(never used for training). Each photo is used under its original licence:", "",
             "| # | Class | Title | Author | Licence | Source |", "|---|---|---|---|---|---|"]
    for k, s in enumerate(shots, 1):
        m = meta.get(s["image_id"], {})
        lines.append(f"| {k} | {s['class']} | {m.get('Title', '').replace('|', '/')} | {m.get('Author', '')} | "
                     f"[licence]({m.get('License', '')}) | [Flickr]({m.get('OriginalLandingURL', '')}) |")
    lines += ["", "Open Images annotations are © Google LLC, CC BY 4.0."]
    (args.out / "ATTRIBUTION.md").write_text("\n".join(lines) + "\n")
    (args.out / "demo_shots.json").write_text(json.dumps(shots, indent=1))
    print(f"Wrote {video} ({len(ids)} shots, {video.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
