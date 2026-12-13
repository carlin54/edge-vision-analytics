"""axe-core WCAG 2.1 AA audit.

The Overview (new in this release) must have zero serious/critical
violations. Legacy pages are audited and reported, and marked xfail until
they are remediated, so a regression on Overview fails the build while the
known debt stays visible in the report.
"""
import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Page

from support import UI_URL, overview_url, reset, seed

AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
LEGACY = ["cameras", "devices", "streams", "analytics", "captures", "datasets", "training", "models", "settings"]


@pytest.fixture(scope="module", autouse=True)
def seeded():
    reset()
    seed(hours=168)
    yield
    reset()


def serious(page: Page) -> list:
    results = Axe().run(page, options={"runOnly": {"type": "tag", "values": AA_TAGS}})
    return [v for v in results.response["violations"] if v["impact"] in ("serious", "critical")]


def describe(violations) -> str:
    return "\n".join(f"- {v['id']} ({v['impact']}): {v['help']} -> {[n['target'] for n in v['nodes'][:3]]}"
                     for v in violations)


@pytest.mark.parametrize("params", [{}, {"range": "7d", "camera": "garden"}])
def test_overview_has_no_serious_violations(page: Page, params):
    page.goto(overview_url(**params), wait_until="networkidle")
    v = serious(page)
    assert not v, describe(v)


def test_overview_table_view_has_no_serious_violations(page: Page):
    page.goto(overview_url(), wait_until="networkidle")
    page.get_by_test_id("toggle-table").click()
    v = serious(page)
    assert not v, describe(v)


def test_alerts_page_with_form_has_no_serious_violations(page: Page):
    page.goto(f"{UI_URL}/alerts", wait_until="networkidle")
    page.get_by_test_id("alert-new").click()
    v = serious(page)
    assert not v, describe(v)


@pytest.mark.parametrize("path", LEGACY)
def test_legacy_pages(page: Page, path):
    page.goto(f"{UI_URL}/{path}", wait_until="networkidle")
    v = serious(page)
    if v:
        pytest.xfail(f"pre-existing page not yet remediated:\n{describe(v)}")
