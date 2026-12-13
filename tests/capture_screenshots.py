"""Capture the screenshots used in docs/user-guide.md.

    ./tests/run-sit.sh --tier docs        (writes docs/images/*.png)

Uses the same seeded, pinned data as the visual tier, so the guide's
numbers match what a reader gets from `seed_demo_events`.
"""
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from support import UI_URL, overview_url, publish_amqp, reset, seed

OUT = Path("/docs-images")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    reset()
    seed(hours=168)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 1000}, device_scale_factor=2, timezone_id="UTC")
        page = ctx.new_page()

        def ready(url, tall=1000):
            page.set_viewport_size({"width": 1440, "height": tall})
            page.goto(url, wait_until="networkidle")
            page.get_by_test_id("kpi-objects").locator("text=–").wait_for(state="detached")
            page.wait_for_timeout(300)

        ready(overview_url(), tall=1750)
        page.screenshot(path=OUT / "overview.png")

        ready(overview_url())
        page.get_by_test_id("filters").screenshot(path=OUT / "filters.png")

        page.locator("[data-testid=line-chart] svg").focus()
        for _ in range(19):
            page.keyboard.press("ArrowRight")
        page.locator("[data-testid=line-chart]").locator("..").screenshot(path=OUT / "chart-tooltip.png")

        ready(overview_url(range="7d", camera="garden", cls="rabbit"))
        page.screenshot(path=OUT / "filtered-garden-rabbits.png")

        ready(overview_url(range="6h"))
        page.get_by_test_id("toggle-table").click()
        page.get_by_test_id("series-table").locator("..").screenshot(path=OUT / "table-view.png")

        # Live feed: unpinned page, then publish like an edge node would.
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
        page.get_by_test_id("live-feed").locator("..").screenshot(path=OUT / "live-feed.png")

        reset()
        ready_empty = overview_url()
        page.goto(ready_empty, wait_until="networkidle")
        page.get_by_test_id("empty-chart").wait_for()
        page.screenshot(path=OUT / "empty-state.png")
        b.close()
    seed(hours=168)
    print("wrote", sorted(x.name for x in OUT.glob("*.png")))


if __name__ == "__main__":
    main()
