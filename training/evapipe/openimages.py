"""Open Images V7 -> YOLO conversion helpers.

Pure functions only (no network): parsing the bbox CSV, filtering rows,
sampling images per class and writing YOLO label lines. The CLI in
``download_openimages.py`` wires these to HTTP downloads.

Open Images box coordinates are already normalised to [0, 1] as
XMin/XMax/YMin/YMax, so conversion to YOLO (cx, cy, w, h) is exact and
independent of the image resolution we store.
"""
from __future__ import annotations

import csv
import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Mapping, Sequence, Set, TextIO

# Open Images "MID" -> our class name. Order of CLASS_NAMES defines YOLO ids.
CLASS_NAMES: List[str] = ["rabbit", "car", "cat", "dog"]
OPENIMAGES_MIDS: Dict[str, str] = {
    "/m/06mf6": "rabbit",
    "/m/0k4j": "car",
    "/m/01yrx": "cat",
    "/m/0bt9lr": "dog",
}

BBOX_CSV_URLS = {
    "train": "https://storage.googleapis.com/openimages/v6/oidv6-train-annotations-bbox.csv",
    "validation": "https://storage.googleapis.com/openimages/v5/validation-annotations-bbox.csv",
    "test": "https://storage.googleapis.com/openimages/v5/test-annotations-bbox.csv",
}
IMAGE_URL = "https://open-images-dataset.s3.amazonaws.com/{split}/{image_id}.jpg"


@dataclass(frozen=True)
class Box:
    cls: str
    xmin: float
    xmax: float
    ymin: float
    ymax: float
    group: bool = False
    depiction: bool = False


@dataclass
class ImageRecord:
    image_id: str
    boxes: List[Box] = field(default_factory=list)

    @property
    def classes(self) -> Set[str]:
        return {b.cls for b in self.boxes}

    @property
    def has_group(self) -> bool:
        return any(b.group for b in self.boxes)

    @property
    def has_depiction(self) -> bool:
        return any(b.depiction for b in self.boxes)


def _flag(value: str) -> bool:
    # Open Images uses 1 / 0 / -1 (unknown). Treat only 1 as true.
    return value.strip() == "1"


def iter_target_rows(stream: TextIO, mids: Mapping[str, str] = OPENIMAGES_MIDS) -> Iterator[dict]:
    """Yield CSV rows whose LabelName is one of ``mids``.

    Uses a cheap substring pre-check before the csv parser so we can stream
    the 2+ GB train CSV without parsing every line.
    """
    header_line = stream.readline()
    header = next(csv.reader([header_line]))
    for line in stream:
        if not any(mid in line for mid in mids):
            continue
        row = dict(zip(header, next(csv.reader([line]))))
        if row.get("LabelName") in mids:
            yield row


def group_rows(rows: Iterable[dict], mids: Mapping[str, str] = OPENIMAGES_MIDS) -> Dict[str, ImageRecord]:
    """Group filtered rows by ImageID into ImageRecords."""
    images: Dict[str, ImageRecord] = {}
    for row in rows:
        image_id = row["ImageID"]
        rec = images.setdefault(image_id, ImageRecord(image_id))
        rec.boxes.append(
            Box(
                cls=mids[row["LabelName"]],
                xmin=float(row["XMin"]),
                xmax=float(row["XMax"]),
                ymin=float(row["YMin"]),
                ymax=float(row["YMax"]),
                group=_flag(row.get("IsGroupOf", "0")),
                depiction=_flag(row.get("IsDepiction", "0")),
            )
        )
    return images


def eligible(rec: ImageRecord, allow_depictions: bool = False) -> bool:
    """Reject images we can't label cleanly.

    * Group boxes ("a crowd of cars") cover many instances with one box; keeping
      the image would teach the detector that individual instances are
      background, so the whole image is dropped.
    * Depictions (drawings, toys, Easter-bunny cartoons) are dropped by default
      because the deployment target is real camera footage.
    """
    if rec.has_group:
        return False
    if not allow_depictions and rec.has_depiction:
        return False
    return True


def sample_per_class(
    images: Mapping[str, ImageRecord],
    per_class: int,
    classes: Sequence[str] = CLASS_NAMES,
    seed: int = 0,
    allow_depictions: bool = False,
) -> List[ImageRecord]:
    """Pick up to ``per_class`` eligible images for each class.

    Rarest class is filled first so multi-class images (cat + dog) are spent
    where they're most valuable. An image counts toward every class it holds.
    Deterministic for a given seed.
    """
    rng = random.Random(seed)
    by_class: Dict[str, List[str]] = defaultdict(list)
    for image_id in sorted(images):
        rec = images[image_id]
        if not eligible(rec, allow_depictions):
            continue
        for c in rec.classes:
            by_class[c].append(image_id)
    for ids in by_class.values():
        rng.shuffle(ids)

    counts: Dict[str, int] = defaultdict(int)
    chosen: Dict[str, ImageRecord] = {}
    for cls in sorted(classes, key=lambda c: len(by_class.get(c, []))):
        for image_id in by_class.get(cls, []):
            if counts[cls] >= per_class:
                break
            if image_id in chosen:
                continue
            rec = images[image_id]
            chosen[image_id] = rec
            for c in rec.classes:
                counts[c] += 1
    return [chosen[k] for k in sorted(chosen)]


def to_yolo_lines(rec: ImageRecord, classes: Sequence[str] = CLASS_NAMES, min_size: float = 0.0) -> List[str]:
    """Convert an image's boxes to YOLO txt lines ``cls cx cy w h``."""
    lines = []
    for b in rec.boxes:
        xmin, xmax = sorted((min(max(b.xmin, 0.0), 1.0), min(max(b.xmax, 0.0), 1.0)))
        ymin, ymax = sorted((min(max(b.ymin, 0.0), 1.0), min(max(b.ymax, 0.0), 1.0)))
        w, h = xmax - xmin, ymax - ymin
        if w <= min_size or h <= min_size:
            continue
        cx, cy = xmin + w / 2, ymin + h / 2
        lines.append(f"{classes.index(b.cls)} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
    return lines


def class_histogram(records: Iterable[ImageRecord]) -> Dict[str, Dict[str, int]]:
    """Images and boxes per class, for the dataset card."""
    hist: Dict[str, Dict[str, int]] = {c: {"images": 0, "boxes": 0} for c in CLASS_NAMES}
    for rec in records:
        for c in rec.classes:
            hist[c]["images"] += 1
        for b in rec.boxes:
            hist[b.cls]["boxes"] += 1
    return hist
