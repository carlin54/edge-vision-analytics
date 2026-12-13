import numpy as np
import pytest

from eva_edge.detector import Detection, decode, iou, letterbox, names_from_metadata, nms, scale_boxes
from eva_edge.events import to_payload
from eva_edge.run import parse_line
from eva_edge.tracker import IouTracker, TrackerConfig, line_side

NAMES = ["rabbit", "car", "cat", "dog"]


def head(rows):
    """Build a fake [1, 4+nc, N] YOLO output from (cx, cy, w, h, cls, score) rows."""
    out = np.zeros((1, 4 + len(NAMES), len(rows)), dtype=np.float32)
    for j, (cx, cy, w, h, c, s) in enumerate(rows):
        out[0, :4, j] = (cx, cy, w, h)
        out[0, 4 + c, j] = s
    return out


def test_iou_basic():
    a = np.array([0, 0, 10, 10.0])
    b = np.array([[0, 0, 10, 10], [5, 0, 15, 10], [20, 20, 30, 30.0]])
    np.testing.assert_allclose(iou(a, b), [1.0, 50 / 150, 0.0])


def test_nms_suppresses_overlaps_keeps_best():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60.0]])
    scores = np.array([0.6, 0.9, 0.5])
    assert sorted(nms(boxes, scores, 0.5)) == [1, 2]


def test_decode_thresholds_and_class_aware_nms():
    out = head([
        (50, 50, 20, 20, 2, 0.9),   # cat
        (51, 51, 20, 20, 2, 0.8),   # duplicate cat -> suppressed
        (51, 51, 20, 20, 3, 0.7),   # dog on same spot -> kept (different class)
        (200, 200, 10, 10, 1, 0.1),  # below conf
    ])
    dets = decode(out, NAMES, conf=0.35)
    assert [(NAMES[c], round(s, 2)) for c, s, _ in dets] == [("cat", 0.9), ("dog", 0.7)]
    np.testing.assert_allclose(dets[0][2], [40, 40, 60, 60])


def test_decode_allowed_filters_classes():
    out = head([(50, 50, 20, 20, 1, 0.9), (80, 80, 20, 20, 0, 0.9)])
    dets = decode(out, NAMES, allowed=["rabbit"])
    assert [NAMES[c] for c, _, _ in dets] == ["rabbit"]


def test_decode_empty():
    assert decode(head([(0, 0, 1, 1, 0, 0.01)]), NAMES) == []


def test_letterbox_and_scale_roundtrip():
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    out, scale, pad = letterbox(img, 320)
    assert out.shape == (320, 320, 3) and scale == 0.5 and pad == (0, 40)
    # A box in model space maps back to the original frame.
    assert scale_boxes(np.array([0, 40, 320, 280.0]), scale, pad, (480, 640)) == (0, 0, 640, 480)


def test_names_from_ultralytics_metadata():
    assert names_from_metadata({"names": "{0: 'rabbit', 1: 'car'}"}) == ["rabbit", "car"]
    assert names_from_metadata({}) is None


def det(cls, x, score=0.8):
    return Detection(cls, score, (x, 10, x + 20, 30))


def test_tracker_confirms_after_min_hits_and_exits_after_missed():
    tr = IouTracker(TrackerConfig(min_hits=3, max_missed=2))
    events = []
    for i in range(3):
        events += tr.update([det("cat", 10 + i)], ts=float(i))
    assert [e[0] for e in events] == ["object_entered"]
    for i in range(3, 6):
        events += tr.update([], ts=float(i))
    assert [e[0] for e in events] == ["object_entered", "object_exited"]
    assert events[-1][2]["dwell_s"] == 2.0


def test_tracker_single_frame_blip_never_counted():
    tr = IouTracker(TrackerConfig(min_hits=3, max_missed=1))
    events = tr.update([det("dog", 0)], 0.0) + tr.update([], 1.0) + tr.update([], 2.0)
    assert events == []


def test_tracker_does_not_match_across_classes():
    tr = IouTracker(TrackerConfig(min_hits=1))
    tr.update([det("cat", 0)], 0.0)
    tr.update([det("dog", 0)], 1.0)
    assert sorted(t.cls for t in tr.tracks.values()) == ["cat", "dog"]


def test_tracker_two_objects_get_two_ids():
    tr = IouTracker(TrackerConfig(min_hits=1))
    ev = tr.update([det("car", 0), det("car", 200)], 0.0)
    assert len({t.track_id for _, t, _ in ev}) == 2


def test_line_crossing_emitted_once_with_direction():
    tr = IouTracker(TrackerConfig(min_hits=1, line=((100, 0), (100, 100))))
    events = []
    for i, x in enumerate([40, 60, 85, 95, 110, 130]):  # centre = x + 10 crosses x=100
        events += tr.update([det("car", x)], float(i))
    crossings = [e for e in events if e[0] == "line_crossing"]
    assert len(crossings) == 1 and crossings[0][2]["direction"] in ("in", "out")


def test_line_side():
    assert line_side((0, 1), (0, 0), (1, 0)) == 1
    assert line_side((0, -1), (0, 0), (1, 0)) == -1
    assert line_side((0.5, 0), (0, 0), (1, 0)) == 0


def test_flush_closes_confirmed_tracks_only():
    tr = IouTracker(TrackerConfig(min_hits=2))
    tr.update([det("cat", 0), det("dog", 300)], 0.0)
    tr.update([det("cat", 1)], 1.0)
    assert [(e[0], e[1].cls) for e in tr.flush()] == [("object_exited", "cat")]


def test_payload_schema_matches_backend():
    tr = IouTracker(TrackerConfig(min_hits=1))
    (_, track, extra), = tr.update([det("rabbit", 10)], 1_700_000_000.0)
    p = to_payload("object_entered", track, extra, camera_id="garden", device_id="d1", frame_shape=(100, 200),
                   model="m.onnx")
    assert p["class"] == "rabbit" and p["tracker_id"] == "garden-1"
    assert p["ts"].startswith("2023-11-14T22:13:20")
    assert p["bbox"] == {"x": 0.05, "y": 0.1, "w": 0.1, "h": 0.2}
    assert p["attrs"] == {"model": "m.onnx"}


def test_parse_line_validates():
    assert parse_line("0.5,0,0.5,1") == ((0.5, 0.0), (0.5, 1.0))
    import argparse
    with pytest.raises(argparse.ArgumentTypeError):
        parse_line("1,2,3")


def test_payload_tracker_id_includes_run_id():
    tr = IouTracker(TrackerConfig(min_hits=1), next_id=41)
    (_, track, extra), = tr.update([det("dog", 10)], 0.0)
    p = to_payload("object_entered", track, extra, camera_id="yard", device_id="d", frame_shape=(100, 100),
                   run_id="abc")
    assert p["tracker_id"] == "yard-abc-41"
