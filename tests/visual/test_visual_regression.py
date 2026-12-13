"""Pixel-diff the Overview against golden baselines.

Baselines are only valid from the pinned Playwright image in
docker-compose.test.yml (fonts and anti-aliasing differ across OSes).
Regenerate with:  ./tests/run-sit.sh --tier visual -- --update-baselines
"""
import io
from pathlib import Path

import pytest
from PIL import Image
from pixelmatch.contrib.PIL import pixelmatch
from playwright.sync_api import Page, expect

from support import TABLET, overview_url, reset, seed

BASELINES_DIR = Path(__file__).parent / "baselines"
DIFFS_DIR = Path(__file__).parent / "diffs"

MAX_DIFF_RATIO = 0.002  # 0.2% of pixels


@pytest.fixture(scope="module", autouse=True)
def seeded():
    reset()
    seed(hours=168)
    yield
    reset()


def compare(actual_png: bytes, name: str, update: bool) -> None:
    baseline = BASELINES_DIR / f"{name}.png"
    if update or not baseline.exists():
        BASELINES_DIR.mkdir(parents=True, exist_ok=True)
        baseline.write_bytes(actual_png)
        if not update:
            pytest.skip(f"Baseline {baseline.name} created; re-run to compare")
        return
    actual = Image.open(io.BytesIO(actual_png)).convert("RGBA")
    expected = Image.open(baseline).convert("RGBA")
    if actual.size != expected.size:
        _save_diff(name, actual, expected, None)
        pytest.fail(f"{name}: size {actual.size} != baseline {expected.size}")
    diff = Image.new("RGBA", actual.size)
    n = pixelmatch(actual, expected, diff, threshold=0.1, includeAA=False)
    ratio = n / (actual.size[0] * actual.size[1])
    if ratio > MAX_DIFF_RATIO:
        _save_diff(name, actual, expected, diff)
        pytest.fail(f"{name}: {ratio:.3%} pixels differ (limit {MAX_DIFF_RATIO:.1%}); see tests/visual/diffs/")


def _save_diff(name, actual, expected, diff):
    DIFFS_DIR.mkdir(parents=True, exist_ok=True)
    actual.save(DIFFS_DIR / f"{name}-actual.png")
    expected.save(DIFFS_DIR / f"{name}-expected.png")
    if diff is not None:
        diff.save(DIFFS_DIR / f"{name}-diff.png")


def ready(page: Page, url: str, tall: bool = True) -> Page:
    # <main> is the scroll container, so full_page can't see below the fold:
    # make the viewport tall enough to hold the whole dashboard instead.
    if tall:
        page.set_viewport_size({"width": page.viewport_size["width"], "height": 2000})
    page.goto(url, wait_until="networkidle")
    expect(page.get_by_test_id("kpi-objects")).not_to_contain_text("–")
    page.wait_for_timeout(300)
    return page


def test_overview_24h(page: Page, update_baselines):
    compare(ready(page, overview_url()).screenshot(full_page=True), "overview-24h", update_baselines)


def test_overview_7d_garden(page: Page, update_baselines):
    compare(ready(page, overview_url(range="7d", camera="garden")).screenshot(full_page=True),
            "overview-7d-garden", update_baselines)


def test_overview_tooltip(page: Page, update_baselines):
    ready(page, overview_url())
    page.locator("[data-testid=line-chart] svg").focus()
    for _ in range(18):
        page.keyboard.press("ArrowRight")
    expect(page.get_by_test_id("chart-tooltip")).to_be_visible()
    compare(page.get_by_test_id("line-chart").screenshot(), "overview-tooltip", update_baselines)


def test_overview_table_view(page: Page, update_baselines):
    ready(page, overview_url(range="6h"))
    page.get_by_test_id("toggle-table").click()
    compare(page.get_by_test_id("series-table").screenshot(), "overview-table", update_baselines)


def test_overview_tablet(page: Page, update_baselines):
    page.set_viewport_size(TABLET)
    compare(ready(page, overview_url()).screenshot(full_page=True), "overview-tablet", update_baselines)


def test_overview_phone(page: Page, update_baselines):
    page.set_viewport_size({"width": 390, "height": 844})
    compare(ready(page, overview_url()).screenshot(full_page=True), "overview-phone", update_baselines)


def test_overview_empty(page: Page, update_baselines):
    reset()
    page.set_viewport_size({"width": 1440, "height": 2000})
    page.goto(overview_url(), wait_until="networkidle")
    expect(page.get_by_test_id("empty-chart")).to_be_visible()
    compare(page.screenshot(full_page=True), "overview-empty", update_baselines)
    seed(hours=168)
