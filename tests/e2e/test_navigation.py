"""Shell navigation: every sidebar entry routes client-side and renders."""
import re

import pytest
from playwright.sync_api import Page, expect

from support import UI_URL

NAV = ["Overview", "Cameras", "Devices", "Live Streams", "Analytics", "Dashboards", "Captures",
       "Datasets & Annotation", "Training", "Models", "Alerts", "Settings"]


def test_root_redirects_to_overview(page: Page):
    page.goto(UI_URL)
    expect(page).to_have_url(re.compile(r"/overview$"))
    expect(page.get_by_role("heading", name="Overview")).to_be_visible()


@pytest.mark.parametrize("label", NAV)
def test_nav_link_routes(page: Page, label):
    page.goto(f"{UI_URL}/overview")
    page.evaluate("window.__spa = 'alive'")
    page.get_by_role("link", name=label, exact=True).click()
    link = page.get_by_role("link", name=label, exact=True)
    expect(link).to_have_class(re.compile(r"bg-gray-800"))
    assert page.evaluate("window.__spa") == "alive", "navigation caused a full reload"


def test_no_console_errors_on_overview(page: Page):
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(f"{UI_URL}/overview?until=2026-12-12T12:00:00Z", wait_until="networkidle")
    assert errors == []
