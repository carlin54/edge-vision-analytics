"""API contract tests against the running stack (Postgres, not SQLite)."""
import pytest

from support import PINNED_ISO, api, reset, seed, summary


@pytest.fixture(scope="module", autouse=True)
def seeded():
    reset()
    n = seed(hours=168)
    yield n
    reset()


def test_health():
    with api() as c:
        assert c.get("/api/health/").json()["status"] == "healthy"


def test_summary_totals_consistent(seeded):
    s = summary(range="7d")
    assert s["totals"]["events"] == seeded
    assert sum(c["events"] for c in s["by_class"]) == seeded
    assert sum(c["events"] for c in s["by_camera"]) == seeded
    assert {c["cls"] for c in s["by_class"]} == {"rabbit", "car", "cat", "dog"}
    assert s["totals"]["objects"] == sum(c["objects"] for c in s["by_class"])
    # An object present across an hour boundary counts in both hours.
    assert sum(s["by_hour_of_day"]) >= s["totals"]["objects"]


def test_objects_fewer_than_events():
    s = summary(range="24h")
    assert 0 < s["totals"]["objects"] < s["totals"]["events"]


def test_ranges_are_nested():
    totals = [summary(range=r)["totals"]["objects"] for r in ("1h", "6h", "24h", "7d")]
    assert totals == sorted(totals)


def test_camera_filter():
    s = summary(range="7d", camera_id="garden")
    assert [c["camera_id"] for c in s["by_camera"]] == ["garden"]
    assert {c["cls"] for c in s["by_class"]} <= {"rabbit", "cat"}


def test_class_filter_multi():
    s = summary(range="7d", cls="rabbit,dog")
    assert {c["cls"] for c in s["by_class"]} == {"rabbit", "dog"}


@pytest.mark.parametrize("rng,bucket,n", [("1h", "minute", 60), ("24h", "hour", 24), ("7d", "day", 7)])
def test_timeseries_bucket_counts(rng, bucket, n):
    with api() as c:
        d = c.get("/api/events/timeseries/", params={"range": rng, "until": PINNED_ISO}).json()
    assert d["window"]["bucket"] == bucket
    assert len(d["buckets"]) in (n, n + 1)  # +1 when the window start isn't bucket-aligned
    for s in d["series"]:
        assert len(s["objects"]) == len(d["buckets"])


def test_timeseries_matches_summary_per_class():
    with api() as c:
        d = c.get("/api/events/timeseries/", params={"range": "24h", "until": PINNED_ISO}).json()
    s = summary(range="24h")
    for series in d["series"]:
        row = next(r for r in s["by_class"] if r["cls"] == series["cls"])
        # An object spanning two buckets counts in both, so the sum is >= the total.
        assert sum(series["objects"]) >= row["objects"]
        assert sum(series["events"]) == row["events"]


@pytest.mark.parametrize("params", [{"range": "1y"}, {"bucket": "week"}, {"until": "not-a-date"}])
def test_bad_params_are_400(params):
    with api() as c:
        r = c.get("/api/events/summary/", params=params)
    assert r.status_code == 400 and "error" in r.json()


def test_facets():
    with api() as c:
        f = c.get("/api/events/facets/").json()
    assert f == {"cameras": ["backyard", "driveway", "garden", "street"], "classes": ["car", "cat", "dog", "rabbit"]}


def test_events_list_filter_and_pagination():
    with api() as c:
        d = c.get("/api/events/", params={"cls": "rabbit"}).json()
    assert d["count"] > 50 and len(d["results"]) == 50
    assert all(e["cls"] == "rabbit" for e in d["results"])
