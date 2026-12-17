# Testing

There are three layers of tests. All of them run in CI (`.github/workflows/ci.yml`).

| Layer | Where | Needs | Runs in |
|---|---|---|---|
| Unit | `services/django/events/tests`, `services/edge/tests`, `training/tests` | Python only (SQLite, in-memory channel layer) | about 2 s |
| SIT (system integration) | `tests/` | Docker | about 2 min per tier |
| Build checks | frontend `tsc` + `vite build`, `makemigrations --check` | Node / Python | about 30 s |

## Unit tests

```bash
cd services/django && pip install -r requirements.txt pytest pytest-django && pytest
cd services/edge   && pip install -r requirements.txt pytest && pytest
cd training        && pip install pytest && pytest
```

Django unit tests use `analytics/settings_test.py` (SQLite in memory plus the
in-memory channel layer), so they need no services.

## SIT tiers

`docker-compose.test.yml` starts Postgres, RabbitMQ, Redis, the API, the event
worker and a production build of the UI. A Playwright runner container then
drives them. The API runs with `EVA_TEST_MODE=1`, which turns on
`/api/test/reset`, `/api/test/seed` and `/api/test/ingest`. Those endpoints
return 404 otherwise, and a unit test checks that.

```bash
./tests/run-sit.sh                          # all tiers
./tests/run-sit.sh --tier e2e               # one tier
./tests/run-sit.sh --tier visual -- --update-baselines
./tests/run-sit.sh --tier docs              # regenerate docs/images/manual (README screenshots)
./tests/run-sit.sh --keep                   # leave the stack up for debugging
```

Reports (JUnit XML plus self-contained HTML) are written to `test-results/`.
When a visual test fails, the actual, expected and diff images go to
`tests/visual/diffs/`.

| Tier | What it proves |
|---|---|
| **integration** | The API contract on real Postgres: totals add up across class, camera and hour; ranges nest; filters; 400s on bad input. The real pipeline: events published to RabbitMQ are persisted by the worker, a malformed message doesn't block the queue, and the class-filtered alert regression stays fixed. |
| **e2e** | Playwright on the built UI. Every nav link routes client-side without a reload. KPIs equal the API numbers. Range, camera and class filters update the URL and data. Class colours stay fixed when series are hidden. Tooltips work on hover and keyboard. Table view, deep links and unpinning work. An event published to RabbitMQ appears in the live feed over WebSocket. An alert rule created in the form fires on matching events only, shows in live alerts and in its trigger history. Empty and API-error states render. No console errors. |
| **visual** | Pixel diffs (pixelmatch, 0.2% budget) of the Overview at desktop, tablet and phone sizes, plus tooltip, table and empty states. Data is pinned to `2026-12-12T12:00Z` with a fixed seed, so screenshots are deterministic. Baselines are only valid when rendered by the runner image (`mcr.microsoft.com/playwright/python:v1.61.0-jammy`). |
| **a11y** | axe-core WCAG 2.1 AA on the Overview, its table view, and the Alerts page with its form open, must have zero serious or critical violations. Every other legacy page is audited too, and reported as an expected failure until it is fixed. Tab reachability and order. Keyboard operation of the range buttons and class toggles. Visible focus. 24 px minimum targets (WCAG 2.2 SC 2.5.8). Charts have text alternatives. No horizontal scrolling at 320 px. |
| **perf** | On about 40k events: `summary` and `timeseries` p95 under 500 ms. RabbitMQ ingest at 150 events/s or more. Overview usable within 2.5 s. CI relaxes the budgets 3x (`PERF_THRESHOLD_MULTIPLIER=3`). |

Last local run (4 vCPU cloud VM, with model training running at the same time):

| Tier | Result |
|---|---|
| integration | 18 passed |
| e2e | 30 passed |
| visual | 7 passed |
| a11y | 20 passed |
| perf | 6 passed (summary 7d p95 300 ms, timeseries 7d p95 121 ms, ingest 158 ev/s, Overview usable in 1.06 s) |

### Writing new SIT tests

* Use `support.reset()` and `support.seed()` in a module-scoped fixture so each
  module starts from known data.
* Pin the window with `overview_url()` and `PINNED_ISO`. Never assert numbers
  computed against "now".
* Prefer `data-testid` hooks and roles over CSS classes.
