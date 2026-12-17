"""Alerts: create a rule in the console, then trigger it like an edge node would."""
import uuid
from datetime import datetime, timezone

from playwright.sync_api import Page, expect

from support import UI_URL, api, publish_amqp, reset


def _delete_rules():
    with api() as c:
        for r in c.get("/api/alerts/").json()["results"]:
            c.delete(f"/api/alerts/{r['id']}/")


def test_rule_needs_a_name(page: Page):
    page.goto(f"{UI_URL}/alerts", wait_until="networkidle")
    page.get_by_test_id("alert-new").click()
    page.get_by_test_id("alert-save").click()
    expect(page.get_by_role("alert")).to_have_text("Give the rule a name.")


def test_rule_created_in_ui_fires_on_matching_events(page: Page):
    reset()
    _delete_rules()
    cam = f"veg-{uuid.uuid4().hex[:5]}"
    page.goto(f"{UI_URL}/alerts", wait_until="networkidle")
    page.get_by_test_id("alert-new").click()
    page.get_by_label("Rule name").fill("Rabbits in the veg patch")
    page.get_by_label("When").select_option("object_entered")
    page.get_by_label("Class").select_option("rabbit")
    page.get_by_label("Camera ID (blank for any)").fill(cam)
    page.get_by_label("At least this many events").fill("2")
    page.get_by_label("Within (seconds)").fill("600")
    page.get_by_test_id("alert-save").click()

    rule = page.get_by_test_id("alert-rule").filter(has_text="Rabbits in the veg patch")
    expect(rule).to_contain_text(f"camera: {cam}")
    expect(rule).to_contain_text("class: rabbit")

    page.wait_for_timeout(1500)  # let the alerts WebSocket connect
    now = datetime.now(timezone.utc).isoformat()
    # A cat does not match the rule; two rabbits do.
    publish_amqp([{"camera_id": cam, "event_type": "object_entered", "class": c, "tracker_id": f"{cam}-{i}",
                   "score": 0.9, "ts": now} for i, c in enumerate(["rabbit", "cat", "rabbit"])])
    expect(page.get_by_test_id("live-alerts")).to_contain_text("Rabbits in the veg patch", timeout=15000)
    expect(page.get_by_test_id("live-alerts")).to_contain_text("2 object entered events")

    page.reload(wait_until="networkidle")
    rule.get_by_role("button", name="Rabbits in the veg patch").click()
    expect(rule.get_by_test_id("trigger-history")).to_contain_text("count: 2 in 600s")
    _delete_rules()
