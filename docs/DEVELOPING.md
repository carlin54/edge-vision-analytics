# Developing Edge Vision Analytics

## Layout

| Folder | What it is |
|---|---|
| `services/edge` | The CPU edge node: `detector.py` (letterbox, ONNX inference, YOLO output decoding, NMS), `tracker.py` (IoU tracker with enter, exit and line-crossing events), `events.py` (the JSON event), `publishers.py` (stdout, JSON lines, RabbitMQ) and `run.py` (the command line) |
| `services/django` | The API, WebSocket server and workers. App `events` holds everything; project settings are in `analytics/` |
| `services/frontend` | The console: React, TypeScript, Vite, Tailwind, TanStack Query |
| `services/deepstream`, `services/triton` | The GPU edge path (C++, DeepStream 8, Triton). Its event publishing is a stub; see [known issues](known-issues.md) |
| `services/grafana` | Provisioned Grafana data source and dashboards |
| `training` | Open Images download, training, evaluation, ONNX export and the demo clip builder |
| `models` | The shipped ONNX model and its `report.json` |
| `media` | The demo clip, its photo credits and `demo_shots.json` (what each shot contains) |
| `examples` | Small files used in the README: a real edge-node output, an alert rule, an event publisher, a training data file |
| `tests` | The system tests (SIT) and the screenshot script, run in Docker by `run-sit.sh` |
| `docs` | Architecture, testing, known issues, this file, the acceptance test and the README's images |

Inside `services/django/events`:

- `detection_analytics.py`: the Overview's numbers. `parse_window` (range, `until`, bucket size), `summary`, `timeseries` (zero-filled), `count_objects` (distinct camera and tracker pairs) and `alert_window_count`. No HTTP in here, so it is unit-tested directly.
- `ingest.py`: one event from JSON to the database, to browsers and through the alert rules. The RabbitMQ consumer (`management/commands/consume_events.py`) and the test endpoint both call it.
- `demo_data.py` and `management/commands/seed_demo_events.py`: the synthetic history.
- `views.py`: the REST API. `EventViewSet` has the `summary`, `timeseries` and `facets` actions. The `api/test/*` endpoints return 404 unless `EVA_TEST_MODE=1`.
- `consumers.py`, `routing.py`: WebSockets (`/ws/events/`, `/ws/alerts/`).

Inside `services/frontend/src`:

- `pages/OverviewPage.tsx`: the Overview. Filters live in the URL (`range`, `camera`, `cls`, `until`).
- `components/charts/`: `LineChart` (crosshair, keyboard, end labels), `BarList`, `HourColumns`.
- `lib/analytics.ts`: API types, the fixed class colours and number formatting.
- `pages/AlertsPage.tsx`: alert rules, live alerts and trigger history.
- The other pages came with the original project and have navigation and accessibility checks but no behaviour tests.

## Running pieces on their own

```bash
# API on SQLite with an in-memory channel layer: no Postgres, Redis or RabbitMQ
cd services/django
DJANGO_DB=sqlite CHANNEL_LAYER=memory python manage.py migrate
DJANGO_DB=sqlite CHANNEL_LAYER=memory python manage.py seed_demo_events --hours 168
DJANGO_DB=sqlite CHANNEL_LAYER=memory daphne -p 8080 analytics.asgi:application

# Console against it
cd services/frontend && npm ci && npm run dev       # http://localhost:5173

# Edge node, printing events
cd services/edge && python -m eva_edge.run --model ../../models/eva-yolo11n-416.onnx \
  --source ../../media/demo.mp4 --camera-id garden
```

## Tests

| Suite | Where | Covers |
|---|---|---|
| Django unit | `services/django/events/tests` | Window parsing, summary and timeseries maths, object counting, ingest, alert matching, the test endpoints being off by default |
| Edge unit | `services/edge/tests` | Letterbox and box scaling, IoU, NMS, decoding YOLO output, class names from ONNX metadata, the tracker's enter, exit and line events, the event JSON |
| Training unit | `training/tests` | Filtering the Open Images CSVs, dropping group and depiction boxes, per-class sampling, YOLO label lines, training time across resumes |
| SIT integration | `tests/integration` | The API on real Postgres; events through RabbitMQ to the database; bad messages don't block the queue |
| SIT e2e | `tests/e2e` | The built console in Chromium: navigation, filters, charts, live feed, alerts, empty and error states |
| SIT visual | `tests/visual` | Pixel comparison of the Overview at three sizes and its main states |
| SIT a11y | `tests/a11y` | axe-core WCAG 2.1 AA, keyboard use, focus, target size, 320 px width |
| SIT perf | `tests/perf` | API latency on about 40k events, RabbitMQ ingest rate, Overview load time |

Run one SIT file or test against a stack left running:

```bash
./tests/run-sit.sh --tier e2e --keep                      # start the stack once and keep it
docker compose -p eva-sit -f docker-compose.test.yml run --rm runner pytest e2e/test_alerts.py -v
```

The SIT runner and Django images are built by `run-sit.sh`. If you have built them already,
`SKIP_BUILD=1 ./tests/run-sit.sh` skips that step. Details of each tier are in
[testing.md](testing.md).

## Screenshots and visual baselines

- `./tests/run-sit.sh --tier docs` regenerates every picture in `docs/images/manual/` from `tests/capture_screenshots.py`. Run it after any visible change to the console, and commit the pictures with the change.
- `./tests/run-sit.sh --tier visual -- --update-baselines` regenerates the visual test baselines. Only commit them when the change is intended, and look at the diffs first (`tests/visual/diffs/`).
- Both only give stable pictures inside the runner image, because fonts differ between machines.

`docs/images/demo-live.png` and `docs/images/training/` are not generated by the script. They
come from a run of `docker compose --profile demo up` and from the training run folder.

## Adding a class

The four classes appear in several places, and they must agree:

1. `training/evapipe/openimages.py`: add the Open Images MID to `OPENIMAGES_MIDS`. Find MIDs in Open Images' `class-descriptions-boxable.csv`. Add to the end of `CLASS_NAMES`: the order sets the class numbers.
2. Download and train again (`make data && make train`). The class names are stored inside the ONNX file, so the edge node needs no change beyond its `--classes` default in `services/edge/eva_edge/run.py`.
3. `services/frontend/src/lib/analytics.ts`: add it to `TARGET_CLASSES` and give it a colour in `CLASS_COLORS`. Check the new colour against the others for colour-blind separation; the console never relies on colour alone, but the charts should still be easy to read.
4. `services/frontend/src/pages/AlertsPage.tsx`: add it to `CLASSES`.
5. `services/django/events/demo_data.py`: give it a rate per camera and a time-of-day profile, if the demo data should include it.
6. Regenerate the screenshots and visual baselines.

## Changing the model's input size

The edge node reads the input size from the ONNX file, so a model exported at 640 px works
without changes. It costs about 2.4 times the CPU of 416 px. Use `--stride 2` to compensate.

## Releasing

1. Add an entry to `CHANGELOG.md`.
2. If the model changed, copy `best.onnx` to `models/` with a new name, copy its `report.json` next to it, and update the results in the README and `training/README.md` from that `report.json`.
3. Run the unit tests and `./tests/run-sit.sh`, and regenerate the screenshots.
4. Work through [UAT.md](UAT.md).
5. Tag `vX.Y.Z`.
