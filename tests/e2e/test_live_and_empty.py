"""Live WebSocket feed and empty/error states."""
import uuid
from datetime import datetime, timezone

from playwright.sync_api import Page, expect

from support import UI_URL, publish_amqp, reset


def test_empty_state_guides_user(page: Page):
    reset()
    page.goto(f"{UI_URL}/overview?until=2026-12-12T12:00:00Z", wait_until="networkidle")
    expect(page.get_by_test_id("empty-chart")).to_contain_text("seed demo data")
    expect(page.get_by_test_id("kpi-objects")).to_contain_text("0")
    expect(page.get_by_test_id("peak-hour")).to_contain_text("No activity yet")


def test_event_published_to_rabbitmq_appears_live(page: Page):
    reset()
    page.goto(f"{UI_URL}/overview", wait_until="networkidle")
    expect(page.get_by_test_id("live-status")).to_have_text("Live updates on.", timeout=15000)
    cam = f"cam-{uuid.uuid4().hex[:5]}"
    publish_amqp([{"camera_id": cam, "event_type": "object_entered", "class": "rabbit", "tracker_id": f"{cam}-1",
                   "score": 0.91, "ts": datetime.now(timezone.utc).isoformat()}])
    feed = page.get_by_test_id("live-feed")
    expect(feed).to_contain_text("rabbit", timeout=15000)
    expect(feed).to_contain_text(cam)
    expect(feed).to_contain_text("0.91")


def test_api_down_shows_error(page: Page):
    page.route("**/api/events/summary/**", lambda r: r.fulfill(status=500, body="boom"))
    page.goto(f"{UI_URL}/overview?until=2026-12-12T12:00:00Z")
    expect(page.get_by_role("alert")).to_contain_text("Couldn't load analytics", timeout=15000)
