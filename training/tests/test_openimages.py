import io

import pytest

from evapipe.openimages import (
    CLASS_NAMES,
    Box,
    ImageRecord,
    class_histogram,
    eligible,
    group_rows,
    iter_target_rows,
    sample_per_class,
    to_yolo_lines,
)

HEADER = "ImageID,Source,LabelName,Confidence,XMin,XMax,YMin,YMax,IsOccluded,IsTruncated,IsGroupOf,IsDepiction,IsInside\n"


def csv_text(*rows):
    return io.StringIO(HEADER + "".join(r + "\n" for r in rows))


def test_iter_target_rows_keeps_only_target_classes():
    text = csv_text(
        "a,xclick,/m/06mf6,1,0.1,0.5,0.2,0.6,0,0,0,0,0",  # rabbit
        "a,xclick,/m/01g317,1,0.1,0.5,0.2,0.6,0,0,0,0,0",  # person: dropped
        "b,xclick,/m/0k4j,1,0.0,1.0,0.0,1.0,0,0,0,0,0",  # car
    )
    rows = list(iter_target_rows(text))
    assert [r["LabelName"] for r in rows] == ["/m/06mf6", "/m/0k4j"]


def test_iter_target_rows_ignores_mid_appearing_in_other_column():
    # Substring pre-filter must not leak a row whose label is something else.
    text = csv_text("/m/0k4j,xclick,/m/01g317,1,0,1,0,1,0,0,0,0,0")
    assert list(iter_target_rows(text)) == []


def test_group_rows_maps_mids_and_flags():
    rows = list(iter_target_rows(csv_text(
        "img1,x,/m/01yrx,1,0.1,0.3,0.1,0.3,0,0,0,1,0",
        "img1,x,/m/0bt9lr,1,0.5,0.9,0.5,0.9,0,0,1,0,0",
    )))
    images = group_rows(rows)
    rec = images["img1"]
    assert rec.classes == {"cat", "dog"}
    assert rec.has_depiction and rec.has_group


def test_to_yolo_lines_center_format_and_class_ids():
    rec = ImageRecord("x", [Box("dog", 0.2, 0.6, 0.1, 0.5)])
    (line,) = to_yolo_lines(rec)
    cls, cx, cy, w, h = line.split()
    assert int(cls) == CLASS_NAMES.index("dog")
    assert float(cx) == pytest.approx(0.4)
    assert float(cy) == pytest.approx(0.3)
    assert float(w) == pytest.approx(0.4)
    assert float(h) == pytest.approx(0.4)


def test_to_yolo_lines_clips_and_drops_degenerate():
    rec = ImageRecord("x", [Box("car", -0.1, 1.2, 0.5, 0.5), Box("cat", 0.9, 1.3, 0.0, 0.2)])
    lines = to_yolo_lines(rec)
    # car has zero height -> dropped; cat clipped to [0.9, 1.0]
    assert len(lines) == 1
    _, cx, _, w, _ = lines[0].split()
    assert float(w) == pytest.approx(0.1)
    assert float(cx) == pytest.approx(0.95)


def test_eligible_rejects_group_and_depiction():
    assert eligible(ImageRecord("a", [Box("cat", 0, 1, 0, 1)]))
    assert not eligible(ImageRecord("a", [Box("cat", 0, 1, 0, 1, group=True)]))
    assert not eligible(ImageRecord("a", [Box("cat", 0, 1, 0, 1, depiction=True)]))
    assert eligible(ImageRecord("a", [Box("cat", 0, 1, 0, 1, depiction=True)]), allow_depictions=True)


def _images(spec):
    return {iid: ImageRecord(iid, [Box(c, 0, 0.5, 0, 0.5) for c in classes]) for iid, classes in spec.items()}


def test_sample_per_class_respects_quota_and_is_deterministic():
    spec = {f"car{i}": ["car"] for i in range(20)}
    spec.update({f"rab{i}": ["rabbit"] for i in range(3)})
    images = _images(spec)
    a = sample_per_class(images, per_class=5, seed=1)
    b = sample_per_class(images, per_class=5, seed=1)
    assert [r.image_id for r in a] == [r.image_id for r in b]
    hist = class_histogram(a)
    assert hist["car"]["images"] == 5
    assert hist["rabbit"]["images"] == 3  # all that exist


def test_sample_per_class_multi_class_images_count_for_both():
    images = _images({"both": ["cat", "dog"], "cat2": ["cat"], "dog2": ["dog"]})
    chosen = sample_per_class(images, per_class=1, seed=0)
    hist = class_histogram(chosen)
    assert hist["cat"]["images"] >= 1 and hist["dog"]["images"] >= 1
    assert len(chosen) <= 2


def test_sample_per_class_skips_ineligible():
    images = {"g": ImageRecord("g", [Box("car", 0, 1, 0, 1, group=True)])}
    assert sample_per_class(images, per_class=5) == []

