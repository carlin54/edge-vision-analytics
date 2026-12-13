"""Overview dashboard behaviour against seeded, pinned data."""
import re

import pytest
from playwright.sync_api import Page, expect

from support import overview_url, reset, seed, summary


@pytest.fixture(scope="module", autouse=True)
def seeded():
    reset()
    seed(hours=168)
    yield
    reset()


@pytest.fixture
def overview(page: Page):
    page.goto(overview_url(), wait_until="networkidle")
    expect(page.get_by_test_id("line-chart")).to_be_visible()
    return page


def num(text: str) -> int:
    return int(re.sub(r"[^\d]", "", text))


def test_kpis_match_api(overview: Page):
    s = summary(range="24h")
    assert num(overview.get_by_test_id("kpi-objects").locator("div").nth(1).inner_text()) == s["totals"]["objects"]
    assert num(overview.get_by_test_id("kpi-events").locator("div").nth(1).inner_text()) == s["totals"]["events"]
    expect(overview.get_by_test_id("kpi-cameras")).to_contain_text("4")
    expect(overview.get_by_test_id("pinned-note")).to_contain_text("2026-12-12 12:00")


def test_one_line_per_class_in_fixed_colours(overview: Page):
    lines = overview.locator("[data-testid=line-chart] polyline")
    expect(lines).to_have_count(4)
    colours = {l.get_attribute("data-series"): l.get_attribute("stroke") for l in lines.all()}
    assert colours == {"rabbit": "#257de0", "car": "#f47230", "cat": "#00b894", "dog": "#f2a600"}


def test_range_buttons_update_url_and_data(overview: Page):
    before = overview.get_by_test_id("kpi-objects").inner_text()
    overview.get_by_test_id("range-7d").click()
    expect(overview).to_have_url(re.compile(r"range=7d"))
    expect(overview.get_by_test_id("range-7d")).to_have_attribute("aria-pressed", "true")
    expect(overview.get_by_test_id("kpi-objects")).not_to_have_text(before)
    s = summary(range="7d")
    expect(overview.get_by_test_id("kpi-objects")).to_contain_text(f"{s['totals']['objects']:,}")


def test_class_toggle_hides_series_but_keeps_colours(overview: Page):
    overview.get_by_test_id("class-car").uncheck()
    expect(overview).to_have_url(re.compile(r"cls=rabbit%2Ccat%2Cdog|cls=rabbit,cat,dog"))
    lines = overview.locator("[data-testid=line-chart] polyline")
    expect(lines).to_have_count(3)
    # Colour follows the entity, not its position: dog is still yellow.
    assert overview.locator("polyline[data-series=dog]").get_attribute("stroke") == "#f2a600"
    expect(overview.get_by_test_id("class-bars").locator("li[data-key=car]")).to_have_count(0)


def test_camera_select_filters_everything(overview: Page):
    overview.get_by_test_id("camera-select").select_option("garden")
    expect(overview).to_have_url(re.compile(r"camera=garden"))
    expect(overview.get_by_test_id("kpi-cameras")).to_contain_text("1")
    expect(overview.locator("[data-testid=line-chart] polyline")).to_have_count(2)
    expect(overview.get_by_test_id("camera-table").locator("tbody tr")).to_have_count(1)


def test_camera_table_row_click_applies_filter(overview: Page):
    overview.get_by_test_id("camera-table").get_by_role("button", name="street").click()
    expect(overview.get_by_test_id("camera-select")).to_have_value("street")


def test_tooltip_on_hover_lists_every_class(overview: Page):
    box = overview.locator("[data-testid=line-chart] svg").bounding_box()
    overview.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + 100)
    tip = overview.get_by_test_id("chart-tooltip")
    expect(tip).to_be_visible()
    expect(tip).to_contain_text("UTC")
    for cls in ("rabbit", "car", "cat", "dog"):
        expect(tip).to_contain_text(cls)
    overview.mouse.move(0, 0)
    expect(tip).to_be_hidden()


def test_tooltip_reachable_by_keyboard(overview: Page):
    overview.locator("[data-testid=line-chart] svg").focus()
    overview.keyboard.press("ArrowRight")
    expect(overview.get_by_test_id("chart-tooltip")).to_be_visible()
    overview.keyboard.press("Escape")
    expect(overview.get_by_test_id("chart-tooltip")).to_be_hidden()


def test_table_view_toggle(overview: Page):
    overview.get_by_test_id("toggle-table").click()
    table = overview.get_by_test_id("series-table")
    expect(table).to_be_visible()
    expect(table.locator("thead th")).to_have_count(5)
    assert table.locator("tbody tr").count() > 0
    overview.get_by_test_id("toggle-table").click()
    expect(overview.get_by_test_id("line-chart")).to_be_visible()


def test_deep_link_restores_filters(page: Page):
    page.goto(overview_url(range="6h", camera="backyard", cls="dog"), wait_until="networkidle")
    expect(page.get_by_test_id("range-6h")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_test_id("camera-select")).to_have_value("backyard")
    expect(page.get_by_test_id("class-dog")).to_be_checked()
    expect(page.get_by_test_id("class-cat")).not_to_be_checked()


def test_show_live_unpins(overview: Page):
    overview.get_by_role("button", name="Show live").click()
    expect(overview).not_to_have_url(re.compile(r"until="))
    expect(overview.get_by_test_id("live-status")).to_be_visible()
