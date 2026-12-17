"""Capture the screenshots used in the README's manual.

    ./tests/run-sit.sh --tier docs        (writes docs/images/manual/*.png)

Drives the real console against the SIT stack, with the same seeded, pinned
data as the visual tier, so the numbers in the pictures match what a reader
gets from `seed_demo_events`. Live and alert pictures publish events to
RabbitMQ exactly as an edge node does.
"""
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from support import UI_URL, api, overview_url, publish_amqp, reset, seed

OUT = Path("/docs-images/manual")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    reset()
    seed(hours=168)
    with api() as c:
        for r in c.get("/api/alerts/").json()["results"]:
            c.delete(f"/api/alerts/{r['id']}/")
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=2, timezone_id="UTC")
        page = ctx.new_page()

        def shot(name, locator=None):
            (locator or page).screenshot(path=OUT / name)

        def ready(url, tall=1000):
            page.set_viewport_size({"width": 1440, "height": tall})
            page.goto(url, wait_until="networkidle")
            page.get_by_test_id("kpi-objects").locator("text=–").wait_for(state="detached")
            page.wait_for_timeout(300)

        # 01: the whole Overview, 7 days of seeded history.
        ready(overview_url(), tall=1750)
        shot("01-overview.png")
        # 02: key numbers.
        shot("02-key-numbers.png", page.get_by_test_id("kpi-objects").locator(".."))

        # 03: filters row.
        ready(overview_url())
        shot("03-filters.png", page.get_by_test_id("filters"))

        # 04: chart tooltip, read with the keyboard.
        page.locator("[data-testid=line-chart] svg").focus()
        for _ in range(19):
            page.keyboard.press("ArrowRight")
        shot("04-chart-tooltip.png", page.get_by_test_id("line-chart").locator(".."))

        # 05: the same chart as a table.
        ready(overview_url(range="6h"))
        page.get_by_test_id("toggle-table").click()
        shot("05-table-view.png", page.get_by_test_id("series-table").locator(".."))

        # 06-07: by class and time of day.
        ready(overview_url(), tall=1750)
        shot("06-by-class.png", page.get_by_role("region", name="By class"))
        shot("07-time-of-day.png", page.get_by_role("region", name="Time of day"))

        # 08: by camera.
        shot("08-by-camera.png", page.locator("section[aria-labelledby=cam-title]"))

        # 09: filtered to one camera and one class, the URL a reader can share.
        ready(overview_url(range="7d", camera="garden", cls="rabbit"))
        shot("09-filtered-garden-rabbits.png")

        # 10: live feed: an unpinned page, then events published like an edge node.
        page.set_viewport_size({"width": 1440, "height": 1750})
        page.goto(f"{UI_URL}/overview", wait_until="networkidle")
        page.get_by_text("Live updates on.").wait_for()
        now = datetime.now(timezone.utc).isoformat()
        publish_amqp([{"camera_id": cam, "event_type": et, "class": cls, "tracker_id": f"{cam}-{i}", "score": s,
                       "ts": now} for i, (cam, et, cls, s) in enumerate([
                           ("garden", "object_entered", "rabbit", 0.88), ("street", "line_crossing", "car", 0.93),
                           ("backyard", "object_entered", "dog", 0.81), ("driveway", "object_exited", "cat", 0.77)])])
        page.get_by_test_id("live-feed").get_by_text("rabbit").wait_for()
        page.wait_for_timeout(500)
        shot("10-live-feed.png", page.get_by_role("region", name="Live detections"))

        # 11-12: alerts. New rule form, the rule, then a trigger.
        page.set_viewport_size({"width": 1440, "height": 700})
        page.goto(f"{UI_URL}/alerts", wait_until="networkidle")
        page.get_by_test_id("alert-new").click()
        page.get_by_label("Rule name").fill("Rabbits in the veg patch")
        page.get_by_label("When").select_option("object_entered")
        page.get_by_label("Class").select_option("rabbit")
        page.get_by_label("Camera ID (blank for any)").fill("garden")
        page.get_by_label("At least this many events").fill("2")
        page.get_by_label("Within (seconds)").fill("600")
        shot("11-alert-form.png", page.get_by_test_id("alert-form"))
        page.get_by_test_id("alert-save").click()
        page.get_by_test_id("alert-rule").first.wait_for()
        page.wait_for_timeout(2000)  # let the alerts WebSocket connect
        now = datetime.now(timezone.utc).isoformat()
        publish_amqp([{"camera_id": "garden", "event_type": "object_entered", "class": "rabbit",
                       "tracker_id": f"garden-alert-{i}", "score": 0.9, "ts": now} for i in range(2)])
        page.get_by_test_id("live-alerts").get_by_text("Rabbits in the veg patch").wait_for(timeout=15000)
        page.get_by_role("button", name="Rabbits in the veg patch").click()
        page.get_by_test_id("trigger-history").wait_for()
        page.wait_for_timeout(300)
        shot("12-alert-triggered.png")

        # 13: empty state.
        reset()
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.goto(overview_url(), wait_until="networkidle")
        page.get_by_test_id("empty-chart").wait_for()
        shot("13-empty-state.png")
        b.close()
    with api() as c:
        for r in c.get("/api/alerts/").json()["results"]:
            c.delete(f"/api/alerts/{r['id']}/")
    seed(hours=168)
    print("wrote", sorted(x.name for x in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
