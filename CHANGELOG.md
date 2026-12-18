# Changelog

## Unreleased

### Added
- `docs/architecture.md` rewritten as a full walkthrough with 13 diagrams: the system, the life of one detection, the edge node's pipeline, the tracker's state machine and counting, the backend, the data model, the dashboard, the control plane and captures, training, deployment and testing. It ends with design decisions (each with its reason and cost) and scaling limits.
- A "What this project covers" table at the top of the README, and a table of the diagrams under *How it fits together*.

## 1.0.0 (2026-12-17)

The first complete version: a trained detector, a CPU edge node, an analytics dashboard, tests
and documentation, on top of the original platform code (commit `7164742`).

### Added
- **A trained detector for rabbits, cars, cats and dogs.** `models/eva-yolo11n-416.onnx`: YOLO11n fine-tuned on Open Images V7, 0.888 mAP@50 on 594 held-out test images, 26 ms per frame on a CPU. COCO has no rabbits, so Open Images is the data source.
- **Training pipeline** (`training/`): downloads and filters Open Images, trains, evaluates on val and test, exports ONNX, times it on a CPU and writes `report.json`. `make data`, `make train` and `make train-gpu`. `--resume` continues an interrupted run, and `--report-only` rebuilds a finished run's report.
- **A GPU reference model**: YOLO11s at 640 px trained on an RTX 3080, 0.940 mAP@50 on the same test images. Its report is in `models/`; the 38 MB model file is not committed.
- **CPU edge node** (`services/edge`): ONNX Runtime detector, IoU tracker, enter, exit and line-crossing events, published to RabbitMQ, a file or the screen. Runs in the `demo` compose profile on a bundled demo clip.
- **Overview dashboard**: key numbers, objects over time, by class, by hour of day, by camera and a live feed. Filters in the URL, so views can be shared. Charts readable by keyboard, with a table view.
- **Analytics API**: `/api/events/summary/`, `/timeseries/` and `/facets/`, counting distinct tracked objects rather than raw events.
- `seed_demo_events`: a week of synthetic history for trying the dashboard, labelled as synthetic everywhere.
- **Tests**: 54 unit tests; 81 system tests in Docker across integration, e2e, visual, accessibility and performance tiers; GitHub Actions CI.
- **Documentation**: the README is now the manual, with generated screenshots and training walkthroughs. Added `docs/DEVELOPING.md`, `docs/UAT.md`, `docs/architecture.md`, `docs/testing.md`, `docs/known-issues.md` and `examples/`.

### Changed
- The Alerts form offers the event types edge nodes actually send (*Object entered*, *Object exited*, *Line crossing*) and a class list. It used to offer only zone and dwell events, which nothing sends, so no alert made in the console could ever fire.
- Triton moved out of the default compose profile, so `docker compose up` works without an NVIDIA GPU.
- A one-shot `migrate` service runs before the API and workers.
- The edge node reconnects to a camera stream that drops, instead of exiting.
- Grafana's anonymous visitors are viewers, not admins. Sign in as `admin` (password from `GF_SECURITY_ADMIN_PASSWORD`) to edit dashboards.

### Fixed
- The Django backend crashed on start-up: `admin.py` imported a model that doesn't exist.
- The migrations didn't match the models.
- Grafana's per-class panels queried a column that doesn't exist (`class`, not `cls`).
- Alert rules with a class filter counted events of every class toward their threshold.
- The Alerts page's trigger history was always empty: it read a field the API doesn't return.
- Live alerts showed *undefined* for the event type.
- The console couldn't be built (`tsc` failed on a missing `vite-env.d.ts`).
- The WebSocket hook reconnected after its page closed, and reopened on every render.
- `init-dev-data` ran migrations but never created the dev data.

### Known issues
- The DeepStream (GPU) node doesn't publish events yet.
- The API has no authentication.
- Alert rules have no cool-down.

See [docs/known-issues.md](docs/known-issues.md).
