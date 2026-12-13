# Edge Vision Analytics

**Detect rabbits, cars, cats and dogs on edge cameras, and see what they do over
time.** A full-stack video analytics platform: a YOLO11 detector fine-tuned on
Open Images runs at the edge, publishes tracked-object events over RabbitMQ,
and a Django + React console turns them into a live dashboard.

![Overview dashboard](docs/images/overview.png)

<!-- RESULTS:START -->
| | |
|---|---|
| **Model** | YOLO11n fine-tuned at 416 px; test-split results are pending (see [Results](#results)) |
| **Runs on** | Any CPU (ONNX Runtime, no torch); DeepStream/Triton path for NVIDIA GPUs |
| **Stack** | Python, Django REST + Channels, RabbitMQ, Postgres, Redis, React + TypeScript, Docker |
| **Tests** | 51 unit tests and 79 SIT tests across integration, e2e, visual, a11y and perf, in CI |
<!-- RESULTS:END -->

## Contents

* [Quick start](#quick-start) (no GPU needed)
* [Architecture](#architecture)
* [Results](#results)
* [Repository layout](#repository-layout)
* [Development](#development)
* Docs: [user guide](docs/user-guide.md), [architecture](docs/architecture.md), [training](training/README.md), [testing](docs/testing.md), [known issues](docs/known-issues.md)

## Quick start

```bash
git clone https://github.com/carlin54/edge-vision-analytics && cd edge-vision-analytics
docker compose --profile demo up -d --build
```

Then open **http://localhost:5173**. The `demo` profile starts a CPU edge node
that runs the shipped model on `media/demo.mp4` (Open Images *test* photos,
credited in [`media/ATTRIBUTION.md`](media/ATTRIBUTION.md)). Its detections
reach the Overview live.

To fill the charts with a week of history, add synthetic events. These are
clearly labelled as not model output:

```bash
docker compose run --rm django python manage.py seed_demo_events --hours 168
```

To point it at your own camera, see the [user guide](docs/user-guide.md#6-adding-your-own-camera).

## Architecture

```mermaid
flowchart LR
    CAM[Camera / RTSP / file] --> EDGE["Edge node<br/>ONNX YOLO11 + IoU tracker"]
    EDGE -- "events (fanout)" --> MQ[(RabbitMQ)]
    MQ --> W[Event worker] --> PG[(Postgres)]
    W --> RD[(Redis)] --> API[Django API + WebSocket]
    PG --> API --> UI[React console]
    PG --> GF[Grafana]
    API -- "device config" --> MQ
    OI[Open Images] --> TR[training/] --> ONNX[ONNX model] --> EDGE
```

* **Edge.** `services/edge` is a dependency-light Python node: OpenCV,
  ONNX Runtime and a small IoU tracker. It turns per-frame detections into
  `object_entered`, `object_exited` and `line_crossing` events.
  `services/deepstream` is the GPU path (C++, Triton, NvDCF). Its analytics
  probe is not implemented yet; see [known issues](docs/known-issues.md).
* **Backend.** A worker consumes events, stores them, pushes them to
  WebSocket clients and evaluates alert rules. Analytics endpoints
  (`/api/events/summary/`, `/timeseries/`, `/facets/`) count distinct tracked
  **objects**, not raw events.
* **Console.** The Overview shows KPIs, objects over time per class, a class
  breakdown, a time-of-day profile, a live feed and a per-camera table. It
  has URL-shareable filters, keyboard-readable charts and a table view for
  every chart.

More detail in [docs/architecture.md](docs/architecture.md).

## Results

<!-- MODEL-RESULTS:START -->
Training is in progress; this section is filled from `report.json` when the
run finishes.
<!-- MODEL-RESULTS:END -->

## Repository layout

```
services/
  edge/         CPU edge node (ONNX detector, tracker, AMQP publisher)
  deepstream/   GPU edge node (C++, DeepStream 8, Triton) and NVIDIA sample configs
  django/       API, Channels, RabbitMQ consumers, analytics, training scheduler
  frontend/     React console (Overview dashboard plus management pages)
  grafana/      Provisioned ops dashboards
  triton/       Triton model repository and configs
training/       Open Images dataset builder, train/eval/export, demo-clip builder
models/         Shipped ONNX model and its report.json
media/          Demo clip and photo attribution
tests/          System integration tests (integration, e2e, visual, a11y, perf)
docs/           User guide, architecture, testing, known issues
```

## Development

```bash
# Unit tests (no services needed)
(cd services/django && pytest) ; (cd services/edge && pytest) ; (cd training && pytest)

# Full system tests in Docker, the same as CI
./tests/run-sit.sh                 # or --tier integration|e2e|visual|a11y|perf

# Frontend dev server against a running stack
cd services/frontend && npm ci && npm run dev
```

CI (`.github/workflows/ci.yml`) runs unit tests, the frontend build, a
migration drift check, and each SIT tier as its own job, with HTML reports
uploaded as artifacts.

## Licence

Code: MIT (see `LICENSE`). The model is fine-tuned from Ultralytics YOLO11
weights, which are AGPL-3.0, so the trained weights inherit that licence. The
dataset is Open Images V7: annotations CC BY 4.0, images under their
individual licences. Details are in [training/README.md](training/README.md#licences).
