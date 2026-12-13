# Architecture

Edge Vision Analytics is split into a **data plane** (frames → detections →
events → dashboards) and a **control plane** (which camera runs which model
with which analytics). Everything talks through RabbitMQ so edge nodes can sit
on a different network from the backend.

```mermaid
flowchart LR
    subgraph Edge["Edge node (one per site)"]
        CAM[Cameras / RTSP / files] --> DET
        DET["Detector<br/>CPU: services/edge (ONNX)<br/>GPU: services/deepstream"] --> TRK[Tracker]
        TRK --> EVT[Event builder]
    end

    EVT -- "JSON events<br/>exchange: deepstream.events" --> MQ[(RabbitMQ)]
    MQ --> WRK["django-worker<br/>consume_events"]
    WRK --> PG[(Postgres)]
    WRK -- "group_send" --> RD[(Redis<br/>channel layer)]
    RD --> API["Django API + Channels<br/>(daphne)"]
    PG --> API
    API -- "REST + WebSocket" --> UI["React UI<br/>Overview dashboard"]
    PG --> GF[Grafana]

    API -- "config JSON<br/>queue: deepstream.config.&lt;device&gt;" --> MQ
    MQ -. config .-> DET

    subgraph Training["Training (offline, GPU or CPU)"]
        OI[Open Images V7] --> DL[download_openimages.py] --> TR[train.py] --> ONNX[ONNX model]
    end
    ONNX --> DET
```

## Components

| Component | Path | What it does |
|---|---|---|
| CPU edge node | `services/edge/` | Reads a video file, RTSP stream or webcam. Runs the ONNX detector (numpy pre/post-processing, no torch), tracks objects with an IoU tracker and publishes `object_entered`, `object_exited` and `line_crossing` events. |
| DeepStream edge node | `services/deepstream/` | The GPU path: C++, `nvinferserver` to Triton, NvDCF tracker. **The analytics probe is a stub and publishes no detection events** (see [known issues](known-issues.md)). Config, heartbeat and registration work. |
| Event worker | `services/django/events/management/commands/consume_events.py` | Consumes the fanout exchange, then persists, relays to WebSocket and evaluates alert rules. All logic is in `events/ingest.py`, so tests and the consumer share one code path. |
| API | `services/django/` | DRF + Channels. The dashboard endpoints are `GET /api/events/summary/`, `/timeseries/` and `/facets/`, implemented in `events/detection_analytics.py`. |
| UI | `services/frontend/` | React + Vite + Tailwind. The Overview page is the detections dashboard. The other pages manage cameras, devices, datasets, training and alerts. |
| Grafana | `services/grafana/` | Provisioned SQL dashboards on the same Postgres tables, for ops use. |
| Training | `training/` | Builds the Open Images dataset, fine-tunes YOLO11, evaluates on the held-out test split and exports ONNX. |

## Event schema

Every edge node publishes the same JSON to the `deepstream.events` fanout
exchange:

```json
{
  "device_id": "edge-cpu-1",
  "camera_id": "garden",
  "event_type": "object_entered",
  "class": "rabbit",
  "tracker_id": "garden-17",
  "score": 0.87,
  "ts": "2026-12-12T06:41:03.120000+00:00",
  "bbox": {"x": 0.31, "y": 0.42, "w": 0.18, "h": 0.22},
  "attrs": {"model": "eva-yolo11n-416.onnx"}
}
```

`object_exited` adds `attrs.dwell_s`. `line_crossing` adds `line_id` and
`direction`. The backend also accepts `cls` in place of `class`.

## Objects vs events

A rabbit crossing the lawn produces at least two events (enter and exit). The
dashboard counts **objects**, meaning distinct `(camera_id, tracker_id)` pairs.
It shows raw event counts beside them. Tracker ids must be unique per camera
and per run, so the CPU node prefixes them with the camera id.

The time series counts an object in every bucket it was seen in. For that
reason a chart's buckets can add up to slightly more than the "Objects seen"
total. That is intentional: the chart answers "how many were around at 08:00",
not "how many arrived at 08:00".

## Profiles (docker compose)

| Command | Starts |
|---|---|
| `docker compose up` | Postgres, RabbitMQ, Redis, migrations, API, workers, UI, Grafana (no GPU needed) |
| `--profile demo` | adds `edge-cpu`, which runs the shipped model on `media/demo.mp4` in a loop |
| `--profile gpu` | adds Triton |
| `--profile dev` | DeepStream dev node, RTSP relay and file streamer (NVIDIA GPU + DeepStream) |

## Scaling notes

* The summary endpoint runs one aggregate per class and per camera. On a week
  of dense data (about 40k events) its p95 is about 300 ms (`tests/perf`). Past
  a few million events it needs a rollup table (per minute, camera and class),
  written by the worker.
* One `consume_events` worker sustains about 160 events/s, because it runs an
  alert-rule query per message. Run more workers on the same queue, or batch
  the inserts, if a site produces more.
