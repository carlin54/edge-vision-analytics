"""Keyboard operability, focus visibility and target size on the Overview."""
import pytest
from playwright.sync_api import Page, expect

from support import overview_url, reset, seed

MIN_TARGET = 24  # WCAG 2.2 SC 2.5.8 (AA) minimum target size, CSS px


@pytest.fixture(scope="module", autouse=True)
def seeded():
    reset()
    seed(hours=168)
    yield
    reset()


@pytest.fixture
def overview(page: Page):
    page.goto(overview_url(), wait_until="networkidle")
    return page


def test_every_filter_reachable_by_tab(overview: Page):
    seen = []
    for _ in range(60):
        overview.keyboard.press("Tab")
        tid = overview.evaluate("document.activeElement?.dataset?.testid || document.activeElement?.tagName")
        seen.append(tid)
    for expected in ["range-1h", "range-24h", "range-7d", "camera-select", "class-rabbit", "class-dog", "toggle-table"]:
        assert expected in seen, f"{expected} not reachable by Tab; order was {seen}"


def test_tab_order_follows_visual_order(overview: Page):
    order = []
    for _ in range(40):
        overview.keyboard.press("Tab")
        tid = overview.evaluate("document.activeElement?.dataset?.testid")
        if tid and tid not in order:
            order.append(tid)
    assert order.index("range-1h") < order.index("camera-select") < order.index("class-rabbit") \
        < order.index("toggle-table")


def test_range_buttons_operable_with_keyboard(overview: Page):
    overview.get_by_test_id("range-6h").focus()
    overview.keyboard.press("Enter")
    expect(overview.get_by_test_id("range-6h")).to_have_attribute("aria-pressed", "true")
    overview.get_by_test_id("class-cat").focus()
    overview.keyboard.press("Space")
    expect(overview.get_by_test_id("class-cat")).not_to_be_checked()


def test_focus_is_visible(overview: Page):
    overview.get_by_test_id("range-7d").focus()
    overview.keyboard.press("Tab")  # move focus with keyboard so :focus-visible applies
    style = overview.evaluate("""() => { const s = getComputedStyle(document.activeElement);
        return {outline: s.outlineStyle + ' ' + s.outlineWidth, shadow: s.boxShadow} }""")
    assert style["outline"] != "none 0px" or style["shadow"] != "none", style


def test_interactive_targets_at_least_24px(overview: Page):
    small = overview.evaluate(f"""() => [...document.querySelectorAll('main button, main select, main a, main label')]
        .filter(e => e.offsetParent !== null && !e.closest('p'))  // inline text links are exempt (SC 2.5.8)
        .map(e => {{ const r = e.getBoundingClientRect(); return {{t: e.innerText || e.getAttribute('aria-label'), w: r.width, h: r.height}} }})
        .filter(r => r.w < {MIN_TARGET} || r.h < {MIN_TARGET})""")
    assert not small, f"targets under {MIN_TARGET}px: {small}"


def test_chart_has_text_alternative(overview: Page):
    svg = overview.locator("[data-testid=line-chart] svg")
    expect(svg).to_have_attribute("role", "img")
    assert "arrow keys" in svg.get_attribute("aria-label")
    expect(overview.get_by_test_id("legend")).to_be_visible()


def test_reflow_at_320px_no_horizontal_scroll(page: Page):
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(overview_url(), wait_until="networkidle")
    overflow = page.evaluate("document.querySelector('main').scrollWidth - document.querySelector('main').clientWidth")
    assert overflow <= 1, f"main content overflows horizontally by {overflow}px at 320px"
