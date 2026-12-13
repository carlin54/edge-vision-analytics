"""Performance budgets. Thresholds scale with PERF_THRESHOLD_MULTIPLIER
(CI uses 3x because shared runners are noisy).

Budgets are for a laptop-class host running the whole stack in Docker:
  * summary/timeseries over a week of data (~40k events): p95 < 500 ms
  * RabbitMQ ingest: >= 150 events/s sustained through consume_events
  * Overview usable (KPIs rendered) < 2.5 s after navigation
"""
import os
import statistics
import time
import uuid
from datetime import timedelta

import pytest
from playwright.sync_api import Page, expect

from support import PINNED_END, PINNED_ISO, api, overview_url, publish_amqp, reset, seed, wait_for

MULT = float(os.environ.get("PERF_THRESHOLD_MULTIPLIER", "1"))


def budget(x: float) -> float:
    return x * MULT


@pytest.fixture(scope="module", autouse=True)
def big_dataset():
    reset()
    total = 0
    # Seven distinct seeds stacked over the same week gives ~7x the demo density.
    for s in range(7):
        total += seed(hours=168, seed_value=100 + s)
    yield total
    reset()


def p95(samples):
    return statistics.quantiles(samples, n=20)[18]


@pytest.mark.parametrize("path,params", [
    ("/api/events/summary/", {"range": "7d"}),
    ("/api/events/summary/", {"range": "24h", "cls": "rabbit,cat"}),
    ("/api/events/timeseries/", {"range": "7d"}),
    ("/api/events/timeseries/", {"range": "6h"}),
])
def test_analytics_endpoint_latency(big_dataset, path, params, record_property):
    assert big_dataset > 30000
    times = []
    with api() as c:
        c.get(path, params={**params, "until": PINNED_ISO})  # warm
        for _ in range(20):
            t0 = time.perf_counter()
            r = c.get(path, params={**params, "until": PINNED_ISO})
            times.append((time.perf_counter() - t0) * 1000)
            assert r.status_code == 200
    record_property("p95_ms", round(p95(times), 1))
    assert p95(times) < budget(500), f"p95 {p95(times):.0f} ms over {budget(500):.0f} ms ({big_dataset} events)"


def test_ingest_throughput(record_property):
    cam = f"perf-{uuid.uuid4().hex[:6]}"
    n = 2000
    ts = (PINNED_END - timedelta(minutes=5)).isoformat()
    payloads = [{"camera_id": cam, "event_type": "object_entered", "class": "car", "tracker_id": f"{cam}-{i}",
                 "score": 0.7, "ts": ts} for i in range(n)]
    t0 = time.perf_counter()
    publish_amqp(payloads)

    def done():
        with api() as c:
            return c.get("/api/events/", params={"camera_id": cam}).json()["count"] >= n
    wait_for(done, timeout=budget(60), interval=0.5, message=f"{n} events ingested")
    rate = n / (time.perf_counter() - t0)
    record_property("events_per_s", round(rate))
    assert rate >= 150 / MULT, f"ingest {rate:.0f} ev/s below {150 / MULT:.0f} ev/s"


def test_overview_time_to_usable(page: Page, record_property):
    t0 = time.perf_counter()
    page.goto(overview_url(range="7d"))
    expect(page.get_by_test_id("kpi-objects")).not_to_contain_text("–", timeout=budget(10000))
    expect(page.locator("[data-testid=line-chart] polyline").first).to_be_visible()
    elapsed = time.perf_counter() - t0
    record_property("seconds", round(elapsed, 2))
    assert elapsed < budget(2.5), f"Overview took {elapsed:.2f}s"
