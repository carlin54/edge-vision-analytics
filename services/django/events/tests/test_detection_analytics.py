from datetime import datetime, timedelta, timezone as dt_tz

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from events import detection_analytics as da
from events.demo_data import generate
from events.ingest import event_from_payload, evaluate_alerts, persist_event
from events.models import AlertRule, AlertTrigger, Event

END = datetime(2026, 12, 12, 12, 0, tzinfo=dt_tz.utc)
pytestmark = pytest.mark.django_db


def ev(cls="cat", camera="garden", tracker="t1", minutes_ago=10, etype="object_entered", **kw):
    return persist_event({"class": cls, "camera_id": camera, "tracker_id": tracker, "event_type": etype,
                          "ts": (END - timedelta(minutes=minutes_ago)).isoformat(), **kw})


# ── window parsing ─────────────────────────────────────────────────────────

def test_parse_window_defaults_to_24h_hourly():
    w = da.parse_window({}, now=END)
    assert w.end == END and w.start == END - timedelta(hours=24) and w.bucket == "hour"


@pytest.mark.parametrize("rng,bucket", [("1h", "minute"), ("6h", "minute"), ("24h", "hour"), ("7d", "day")])
def test_default_bucket_scales_with_range(rng, bucket):
    assert da.parse_window({"range": rng}, now=END).bucket == bucket


def test_parse_window_until_pins_end():
    w = da.parse_window({"until": "2026-01-01T00:00:00Z", "range": "1h"})
    assert w.end == datetime(2026, 1, 1, tzinfo=dt_tz.utc)


@pytest.mark.parametrize("params", [{"range": "2y"}, {"bucket": "week"}, {"until": "yesterday"}])
def test_parse_window_rejects_bad_input(params):
    with pytest.raises(da.WindowError):
        da.parse_window(params, now=END)


def test_bucket_starts_zero_filled_and_aligned():
    w = da.parse_window({"range": "1h", "until": "2026-12-12T12:00:30Z"})
    starts = da.bucket_starts(w)
    assert len(starts) == 61  # 11:00:30 floors to 11:00, last bucket 12:00
    assert all(s.second == 0 for s in starts)


# ── summary ───────────────────────────────────────────────────────────────

def test_summary_counts_objects_not_events():
    ev(tracker="a", etype="object_entered")
    ev(tracker="a", etype="object_exited", minutes_ago=5)
    ev(tracker="b", cls="dog")
    s = da.summary(da.parse_window({}, now=END), {})
    assert s["totals"] == {"events": 3, "objects": 2, "cameras": 1, "classes": 2}
    cat = next(c for c in s["by_class"] if c["cls"] == "cat")
    assert cat == {"cls": "cat", "events": 2, "objects": 1, "avg_score": None}


def test_summary_same_tracker_on_two_cameras_is_two_objects():
    ev(camera="a", tracker="1")
    ev(camera="b", tracker="1")
    assert da.summary(da.parse_window({}, now=END), {})["totals"]["objects"] == 2


def test_summary_untracked_events_count_individually():
    ev(tracker="")
    ev(tracker="")
    assert da.summary(da.parse_window({}, now=END), {})["totals"]["objects"] == 2


def test_summary_excludes_events_outside_window():
    ev(minutes_ago=60 * 25)
    ev(minutes_ago=-5)  # in the future relative to END
    assert da.summary(da.parse_window({}, now=END), {})["totals"]["events"] == 0


def test_summary_filters_by_camera_and_class_lists():
    ev(camera="garden", cls="rabbit", tracker="1")
    ev(camera="street", cls="car", tracker="2")
    ev(camera="backyard", cls="dog", tracker="3")
    s = da.summary(da.parse_window({}, now=END), {"camera_id": "garden,street", "cls": "rabbit"})
    assert s["totals"]["objects"] == 1
    assert [c["cls"] for c in s["by_class"]] == ["rabbit"]


def test_summary_hour_of_day_and_peak():
    ev(minutes_ago=30, tracker="x")  # 11:30
    ev(minutes_ago=35, tracker="y")
    ev(minutes_ago=180, tracker="z")  # 09:00
    s = da.summary(da.parse_window({}, now=END), {})
    assert s["by_hour_of_day"][11] == 2 and s["by_hour_of_day"][9] == 1
    assert s["peak_hour"] == 11


def test_summary_empty_has_no_peak():
    s = da.summary(da.parse_window({}, now=END), {})
    assert s["peak_hour"] is None and s["by_class"] == []


# ── timeseries ────────────────────────────────────────────────────────────

def test_timeseries_zero_fills_and_places_counts():
    ev(minutes_ago=30, tracker="a")
    ev(minutes_ago=29, tracker="a", etype="object_exited")
    ev(minutes_ago=30, tracker="b", cls="dog")
    ts = da.timeseries(da.parse_window({"range": "24h"}, now=END), {})
    assert len(ts["buckets"]) == 24
    cat = next(s for s in ts["series"] if s["cls"] == "cat")
    assert cat["objects"][-1] == 1 and cat["events"][-1] == 2
    assert sum(cat["objects"]) == 1


# ── ingest + alerts ───────────────────────────────────────────────────────

def test_event_from_payload_accepts_class_or_cls_and_numeric_tracker():
    assert event_from_payload({"cls": "dog", "tracker_id": 5}).cls == "dog"
    e = event_from_payload({"class": "cat", "tracker_id": 5, "ts": "2026-01-01T00:00:00"})
    assert e.cls == "cat" and e.tracker_id == "5" and e.ts.tzinfo is not None


def test_alert_respects_class_filter_when_counting():
    """Regression: the old consumer counted events of every class toward a class-filtered rule."""
    AlertRule.objects.create(name="3 dogs", event_type="object_entered",
                             condition={"class": "dog", "threshold_count": 3, "window_seconds": 3600})
    now = datetime.now(dt_tz.utc)
    for i in range(2):
        persist_event({"class": "cat", "camera_id": "c", "tracker_id": f"c{i}", "event_type": "object_entered",
                       "ts": now.isoformat()})
    for i in range(2):
        dog = persist_event({"class": "dog", "camera_id": "c", "tracker_id": f"d{i}",
                             "event_type": "object_entered", "ts": now.isoformat()})
        assert evaluate_alerts(dog) == []  # 2 dogs (+2 cats) < 3 dogs
    dog = persist_event({"class": "dog", "camera_id": "c", "tracker_id": "d3", "event_type": "object_entered",
                         "ts": now.isoformat()})
    assert len(evaluate_alerts(dog)) == 1
    assert AlertTrigger.objects.count() == 1


def test_alert_camera_filter_skips_other_cameras():
    AlertRule.objects.create(name="r", event_type="object_entered", condition={"camera_id": "garden"})
    e = persist_event({"class": "cat", "camera_id": "street", "event_type": "object_entered"})
    assert evaluate_alerts(e) == []


# ── demo data ─────────────────────────────────────────────────────────────

def test_demo_data_is_deterministic_and_within_window():
    a, b = list(generate(END, 24, seed=3)), list(generate(END, 24, seed=3))
    assert a == b and len(a) > 100
    for p in a:
        t = datetime.fromisoformat(p["ts"])
        assert END - timedelta(hours=24) <= t < END
    assert {p["class"] for p in a} == {"rabbit", "car", "cat", "dog"}


# ── HTTP API ──────────────────────────────────────────────────────────────

def test_summary_endpoint_and_bad_range():
    c = APIClient()
    ev()
    r = c.get("/api/events/summary/", {"until": END.isoformat()})
    assert r.status_code == 200 and r.json()["totals"]["objects"] == 1
    assert c.get("/api/events/summary/", {"range": "nope"}).status_code == 400


def test_timeseries_and_facets_endpoints():
    c = APIClient()
    ev(camera="garden", cls="rabbit")
    assert c.get("/api/events/timeseries/", {"until": END.isoformat(), "range": "1h"}).status_code == 200
    assert c.get("/api/events/facets/").json() == {"cameras": ["garden"], "classes": ["rabbit"]}


def test_test_endpoints_hidden_unless_test_mode():
    c = APIClient()
    assert c.delete("/api/test/reset").status_code == 404
    assert c.post("/api/test/seed", {}, format="json").status_code == 404


@override_settings(EVA_TEST_MODE=True)
def test_test_endpoints_seed_ingest_reset():
    c = APIClient()
    r = c.post("/api/test/seed", {"end": END.isoformat(), "hours": 6}, format="json")
    assert r.status_code == 200 and r.json()["inserted"] == Event.objects.count() > 0
    r = c.post("/api/test/ingest", {"class": "dog", "camera_id": "x", "event_type": "object_entered"}, format="json")
    assert r.status_code == 201
    assert c.delete("/api/test/reset").status_code == 200
    assert Event.objects.count() == 0
