# Architecture

This document explains how Edge Vision Analytics works, with a diagram for each part. Read it
top to bottom for the whole picture, or jump to a part:

1. [The system at a glance](#1-the-system-at-a-glance)
2. [The life of one detection](#2-the-life-of-one-detection)
3. [Inside the edge node](#3-inside-the-edge-node)
4. [How objects are tracked and counted](#4-how-objects-are-tracked-and-counted)
5. [The backend: ingest, storage, live updates and alerts](#5-the-backend-ingest-storage-live-updates-and-alerts)
6. [The data model](#6-the-data-model)
7. [The dashboard](#7-the-dashboard)
8. [The control plane: devices, cameras and configuration](#8-the-control-plane-devices-cameras-and-configuration)
9. [Training a model](#9-training-a-model)
10. [Deployment](#10-deployment)
11. [How it is tested](#11-how-it-is-tested)
12. [Design decisions](#12-design-decisions)
13. [Scaling and limits](#13-scaling-and-limits)

The diagrams are written in [Mermaid](https://mermaid.js.org), so GitHub draws them and they
change in the same commit as the code they describe.

## 1. The system at a glance

Edge Vision Analytics has two halves joined by a message bus. **Edge nodes** sit next to the
cameras, look at the video and send small JSON events ("a rabbit entered the garden"). The
**backend** stores the events, counts them and shows them on a dashboard. Only events cross the
network, never video, so an edge node can sit behind a slow home or farm connection.

```mermaid
flowchart LR
    subgraph Site["At the cameras"]
        CAM["Cameras<br/>RTSP, files, webcams"] --> EDGE["Edge node<br/>detect, track, emit events"]
    end
    subgraph Server["Backend (Docker Compose)"]
        MQ[(RabbitMQ)] --> W[Event worker]
        W --> PG[(Postgres)]
        W --> RD[(Redis)]
        PG --> API[Django API]
        RD --> API
        PG --> GF[Grafana]
    end
    subgraph Offline["Offline"]
        OI[Open Images V7] --> TR[training/] --> M[ONNX model]
    end
    EDGE -- "JSON events" --> MQ
    API -- "REST + WebSocket" --> UI[React console]
    M -. "deployed to" .-> EDGE
```

| Part | Where | Technology | Role |
|---|---|---|---|
| CPU edge node | `services/edge` | Python, OpenCV, ONNX Runtime | Detects, tracks and publishes events. Runs on any CPU |
| GPU edge node | `services/deepstream`, `services/triton` | C++, DeepStream 8, Triton | The NVIDIA path. Registers and takes configuration, but [does not publish detections yet](known-issues.md#the-deepstream-node-publishes-no-detection-events) |
| Message bus | `rabbitmq` | RabbitMQ 4 | Carries events, heartbeats, registrations, captures and configuration |
| Event worker | `services/django` (`consume_events`) | Django, pika | Stores each event, pushes it to browsers, checks alert rules |
| API | `services/django` | Django REST Framework, Channels, daphne | Analytics endpoints, management API, WebSockets |
| Console | `services/frontend` | React, TypeScript, Vite, Tailwind, TanStack Query | The Overview dashboard and the management pages |
| Grafana | `services/grafana` | Grafana, provisioned SQL dashboards | Operations views on the same database |
| Training | `training/` | Ultralytics YOLO11, Open Images | Builds the dataset, trains, evaluates and exports the model |

## 2. The life of one detection

What happens between a rabbit hopping into view and the dashboard showing it. The times are
from the demo stack on a 4-vCPU machine.

```mermaid
sequenceDiagram
    autonumber
    participant C as Camera
    participant E as Edge node
    participant Q as RabbitMQ
    participant W as Event worker
    participant DB as Postgres
    participant R as Redis
    participant A as API (daphne)
    participant B as Browser

    C->>E: frames (e.g. 15 fps)
    loop every frame (or every Nth with --stride)
        E->>E: detect (~26 ms) and update tracks
    end
    Note over E: 3rd matching frame: the track is confirmed
    E->>Q: object_entered {camera, class, tracker_id, score, ts, bbox}
    Q->>W: deliver (queue deepstream.events.queue)
    W->>DB: INSERT event
    W->>R: group_send "events"
    R->>A: event.message
    A->>B: WebSocket /ws/events/ (Live detections updates)
    W->>DB: count matching events for each alert rule
    alt a rule's threshold is reached
        W->>DB: INSERT alert trigger
        W->>R: group_send "alerts"
        R->>A: alert.triggered
        A->>B: WebSocket /ws/alerts/
    end
    W->>Q: ack
    Note over B: Charts refresh every 15 s from /api/events/summary/ and /timeseries/
    Note over E: ~1 s after the rabbit leaves: object_exited with dwell_s
```

The worker acknowledges a message only after it is stored, so a worker crash redelivers it.
A message that can't be parsed is rejected without requeueing, so one bad message can't block
the queue (an integration test checks this).

## 3. Inside the edge node

`services/edge` is about 520 lines of Python. It needs no PyTorch: the model runs in ONNX
Runtime, and everything around it is NumPy.

```mermaid
flowchart LR
    SRC["Source<br/>file, rtsp://, webcam"] --> READ[Read frame<br/>OpenCV]
    READ --> STRIDE{"Every Nth<br/>frame?"}
    STRIDE -- skip --> READ
    STRIDE -- yes --> LB["Letterbox<br/>resize to 416, pad, keep aspect"]
    LB --> ORT["ONNX Runtime<br/>YOLO11 forward pass"]
    ORT --> DEC["Decode<br/>[1, 4+classes, N] to boxes and scores"]
    DEC --> NMS["Confidence filter (--conf)<br/>+ per-class NMS"]
    NMS --> SCALE[Undo letterbox<br/>to frame pixels]
    SCALE --> TRK["IoU tracker<br/>see section 4"]
    TRK --> EV["Event builder<br/>JSON, normalised bbox,<br/>tracker_id = camera-run-n"]
    EV --> PUB{Publisher}
    PUB --> AMQP["RabbitMQ<br/>--amqp-url"]
    PUB --> JSONL["JSON lines file<br/>--jsonl"]
    PUB --> OUT[stdout]
```

| File | Does |
|---|---|
| `detector.py` | `letterbox`, `decode`, `nms`, `scale_boxes`, and `OnnxDetector`, which reads the input size and class names from the ONNX file itself |
| `tracker.py` | `IouTracker`: matching, the confirm and exit rules, and line crossings |
| `events.py` | Builds the event JSON |
| `publishers.py` | Stdout, JSON lines, and RabbitMQ (retries for about 4 minutes while RabbitMQ starts) |
| `run.py` | The command line, the frame loop, `--loop` and `--realtime` for files, and reconnecting dropped streams |

**Tracker ids** are `<camera>-<run id>-<n>`. The run id comes from the start time, so a
restarted or looping node never reuses an id. Reusing one would make the dashboard merge two
animals into one object (this happened with the looping demo before the fix).

## 4. How objects are tracked and counted

The detector sees a rabbit in each frame separately. The tracker links those detections into
one *track* per rabbit, so the dashboard can count rabbits instead of frames.

```mermaid
stateDiagram-v2
    [*] --> Tentative: unmatched detection starts a track
    Tentative --> Tentative: matched again (hits < 3)
    Tentative --> Confirmed: 3rd match. Emit object_entered
    Tentative --> [*]: missed > 15 frames (never counted, e.g. a one-frame false alarm)
    Confirmed --> Confirmed: matched. Update box, best score.<br/>Centre changed side of the line: emit line_crossing
    Confirmed --> Missing: not matched this frame
    Missing --> Confirmed: matched again within 15 frames
    Missing --> [*]: missed > 15 frames. Emit object_exited with dwell_s
    Confirmed --> [*]: end of file or Ctrl-C. Emit object_exited
```

Matching is greedy and per class: each track, highest score first, takes the unmatched
detection of the same class with the highest overlap (IoU at least 0.3). It is SORT without the
Kalman filter, which is enough for animals and cars that move a little between frames. With
`--stride 2` the limits are scaled (2 hits to confirm, 7 missed frames to exit), so the timing
in seconds stays about the same.

**Counting** happens in the backend, in `events/detection_analytics.py`:

```mermaid
flowchart LR
    EV["Events in the window<br/>(range, camera, classes)"] --> OBJ["Objects = distinct<br/>(camera_id, tracker_id) pairs"]
    EV --> RAW[Events = every message]
    OBJ --> KPI["Objects seen, by class,<br/>by camera, busiest hour"]
    OBJ --> TS["Time series: an object counts<br/>in every bucket it was seen in"]
    RAW --> KPI
```

So one cat crossing the lawn is 2 events and 1 object. A rabbit that stays from 07:55 to 08:10
counts in both the 07:00 and 08:00 buckets, because the chart answers "how many were around at
08:00?", not "how many arrived?". The headline counts it once.

## 5. The backend: ingest, storage, live updates and alerts

All the ways an event can arrive go through one function, `events/ingest.py`, so the
RabbitMQ consumer, the test endpoint and the unit tests run the same code.

```mermaid
flowchart TB
    subgraph In["Ways in"]
        Q["RabbitMQ consumer<br/>consume_events"]
        T["POST /api/test/ingest<br/>(EVA_TEST_MODE only)"]
    end
    Q --> P
    T --> P
    P["event_from_payload<br/>validate, accept class or cls"] --> S["persist_event<br/>INSERT into events_event"]
    S --> L["relay_event<br/>group_send events"]
    S --> AR["evaluate_alerts<br/>for each enabled rule of this event type"]
    AR --> M{"class and camera<br/>match the rule?"}
    M -- no --> X[skip]
    M -- yes --> CNT["alert_window_count<br/>matching events in the window"]
    CNT --> TH{"count >= threshold?"}
    TH -- no --> X
    TH -- yes --> TRG["INSERT AlertTrigger,<br/>set last_triggered,<br/>group_send alerts"]
```

The API serves three analytics endpoints for the dashboard, all with the same filters
(`range` or `since`/`until`, `camera`, `cls`):

| Endpoint | Returns |
|---|---|
| `GET /api/events/summary/` | Totals (objects, events, cameras), per class with mean confidence, per camera, per hour of day, and the busiest hour |
| `GET /api/events/timeseries/` | Objects per bucket per class, with empty buckets filled with zeros so lines don't skip gaps |
| `GET /api/events/facets/` | The cameras and classes that exist, for the filter menus |

WebSockets go through Django Channels, with Redis as the channel layer, so the worker process
can reach browsers connected to the API process: `/ws/events/`, `/ws/alerts/`, `/ws/devices/`
and `/ws/training/<job>/`.

## 6. The data model

The Overview dashboard needs only `Event`. Alerts add `AlertRule` and `AlertTrigger`. The rest
supports the management pages that came with the original project: devices, cameras, models,
datasets and training jobs.

```mermaid
erDiagram
    Event {
        string camera_id
        string device_id
        string event_type "object_entered, object_exited, line_crossing"
        string cls "rabbit, car, cat, dog"
        string tracker_id
        float score
        datetime ts "indexed with camera_id, cls, event_type"
        json bbox
        json attrs
    }
    AlertRule {
        string name
        string event_type
        json condition "class, camera_id, threshold_count, window_seconds"
        bool enabled
        datetime last_triggered
    }
    AlertTrigger {
        datetime triggered_at
        json context "count, window_seconds"
    }
    Device {
        string device_id
        bool online
        datetime last_seen
        string config_queue
        int config_version
    }
    Camera {
        string camera_id
        string rtsp_uri
        string password "plain text, see known issues"
    }
    AnalyticsProfile {
        string name
        json config "lines, zones"
    }
    DeviceCameraAssignment
    ModelRecord {
        string name
        json class_names
    }
    ModelVersion {
        int version
        string onnx_path
        json metrics
    }
    TrainingJob {
        string status "queued, preparing, running, completed, failed"
        json hyperparams
        json progress
    }
    Dataset {
        string name
        json class_names
    }
    DatasetImage {
        string image_path
        json annotations
    }
    FrameCapture {
        string camera_id
        string cls
        float confidence
    }
    CaptureRoute {
        string class_filter
    }

    AlertRule ||--o{ AlertTrigger : fires
    Event ||--o{ AlertTrigger : caused
    Device ||--o{ DeviceCameraAssignment : runs
    Camera ||--o| DeviceCameraAssignment : "assigned to one device"
    AnalyticsProfile ||--o{ DeviceCameraAssignment : "applied with"
    ModelRecord ||--o{ ModelVersion : versions
    ModelRecord |o--o{ Device : "runs on"
    ModelRecord ||--o{ TrainingJob : "trained by"
    TrainingJob }o--o{ Dataset : uses
    Dataset ||--o{ DatasetImage : contains
    Dataset |o--o{ FrameCapture : "routed to"
    Camera |o--o{ CaptureRoute : "filters"
    Dataset ||--o{ CaptureRoute : "receives"
```

`Event` deliberately stores `camera_id` and `device_id` as plain strings, not foreign keys, so
an edge node can report a camera the backend has never heard of (like the CPU demo node), and
deleting a camera doesn't delete its history.

## 7. The dashboard

The Overview (`services/frontend/src/pages/OverviewPage.tsx`) keeps its whole state in the
address bar, so every view can be bookmarked or shared, and the back button works.

```mermaid
flowchart LR
    URL["Address bar<br/>range, camera, cls, until"] --> F[filters]
    F --> Q1["useQuery summary<br/>every 15 s unless until is set"]
    F --> Q2["useQuery timeseries<br/>every 15 s unless until is set"]
    Q3["useQuery facets<br/>every 60 s"] --> MENUS[Camera menu, class list]
    Q1 --> KPI[Key numbers]
    Q1 --> BAR[By class]
    Q1 --> HOUR[Time of day]
    Q1 --> CAMT[By camera]
    Q2 --> LINE["Objects over time<br/>or Show table"]
    WS["WebSocket /ws/events/<br/>paused when until is set"] --> LIVE[Live detections]
    CLICK[User clicks a filter,<br/>a camera name] --> URL
```

The charts are hand-written SVG components (`components/charts/`) rather than a chart library,
for three reasons: every class keeps a fixed colour whatever is filtered (rabbit blue, car
orange, cat green, dog yellow), every chart can be read with the keyboard, and each one has a
text or table alternative. The colours were checked for colour-blind separation, and lines are
labelled by name so colour is never the only cue.

## 8. The control plane: devices, cameras and configuration

Besides events, the backend manages the GPU edge devices. This part came with the original
project. It works for registration, heartbeats and configuration; the CPU edge node doesn't use
it, since it is configured on its command line.

```mermaid
sequenceDiagram
    autonumber
    participant D as GPU edge device
    participant Q as RabbitMQ
    participant RW as Registrations worker
    participant HW as Heartbeat worker
    participant DB as Postgres
    participant A as API
    participant U as Console (Devices page)

    D->>Q: register {device_id, GPU, CUDA, max_streams} (queue deepstream.register)
    Q->>RW: deliver
    RW->>DB: create or update Device, online
    RW->>Q: declare deepstream.config.<device_id>
    alt the device already has cameras and a model
        RW->>Q: publish its configuration
    end
    loop every few seconds
        D->>Q: heartbeat {telemetry} (fanout deepstream.heartbeat)
        Q->>HW: deliver
        HW->>DB: last_seen = now, telemetry
        HW->>A: devices group: status update
        A->>U: WebSocket /ws/devices/
    end
    Note over HW: Every second: no heartbeat for 3 s marks a device offline
    U->>A: assign a camera and an analytics profile to the device
    A->>DB: save the assignment, config_version + 1
    A->>Q: publish the configuration (cameras, model, lines, zones)
    Q->>D: deepstream.config.<device_id>
    D->>D: rebuild the pipeline
```

**Frame captures** close the loop from cameras back to training: a device can upload frames of
low-confidence tracks, capture routes file them into datasets by class, and those datasets feed
training jobs.

```mermaid
flowchart LR
    DEV[Edge device] -- "frames of low-confidence tracks" --> CAPQ[(deepstream.captures)]
    CAPQ --> CW[Captures worker] --> FC[FrameCapture]
    FC --> ROUTE{"Capture route<br/>matches class and camera?"}
    ROUTE -- yes --> DS[Dataset]
    DS --> ANN["Datasets & Annotation page<br/>correct the boxes"]
    ANN --> JOB["Training job<br/>(Training page)"]
    JOB --> SCHED["Training scheduler<br/>starts a GPU container"] --> MV[New ModelVersion]
    MV --> DEPLOY[Assign to devices] --> DEV
```

The console's training path (the scheduler and `services/training`) is separate from the
`training/` folder that made the shipped model. It came with the original project, needs an
NVIDIA GPU and the Docker socket, and isn't covered by the tests.

## 9. Training a model

`training/` turns public data into the ONNX file the edge node runs. Every number in the docs
comes from the `report.json` it writes.

```mermaid
flowchart TB
    subgraph Data["make data: download_openimages.py"]
        CSV["Open Images box lists<br/>(train CSV is 2.2 GB, streamed)"] --> FILT["Keep rows for 4 classes<br/>rabbit /m/06mf6, car /m/0k4j,<br/>cat /m/01yrx, dog /m/0bt9lr"]
        FILT --> ELIG["Drop images with group boxes<br/>and drawings, toys, cartoons"]
        ELIG --> SAMP["Sample per class,<br/>rarest class first, fixed seed"]
        SAMP --> DLI["Download from the public bucket,<br/>shrink to 640 px"]
        DLI --> LAB["YOLO labels, data.yaml,<br/>dataset_card.json"]
    end
    subgraph Train["make train: train.py"]
        LAB --> FT["Fine-tune YOLO11<br/>from COCO weights"]
        FT --> BEST[best.pt]
        BEST --> VAL[Evaluate on val]
        BEST --> TEST["Evaluate on the held-out test split"]
        BEST --> EXP[Export ONNX]
        EXP --> BENCH[Time it on the CPU]
        VAL --> REP[report.json]
        TEST --> REP
        BENCH --> REP
    end
    EXP --> MOD["models/*.onnx"] --> EDGE[Edge node]
    MOD --> CLIP["make_demo_clip.py and eval_demo_clip.py<br/>end-to-end check: 12 of 12 shots"]
```

The splits follow Open Images' own: its train split trains, its validation split picks the
best epoch, and its test split is used once, at the end. Test images were never seen in training
or used to choose anything, so the test numbers are a fair estimate on photos of this kind.

| Model | Trained on | Test mAP@50 | CPU time per frame | Shipped |
|---|---|---|---|---|
| YOLO11n, 416 px | 4-vCPU VM, 125 min, 3,150 images | 0.888 | 26 ms | Yes |
| YOLO11s, 640 px | RTX 3080, 264 min, 8,186 images | 0.940 | about 8x the compute | No, a reference ([why](../README.md#model-results)) |

## 10. Deployment

Everything runs from one `docker-compose.yaml`. Profiles add the optional parts, so a plain
`docker compose up` works on a machine without an NVIDIA GPU.

```mermaid
flowchart TB
    subgraph Default["docker compose up (always)"]
        PG[("postgres<br/>:5432")]
        MQ[("rabbitmq<br/>:5672, :15672")]
        RD[("redis<br/>:6379")]
        MIG["migrate<br/>(runs once, before<br/>the API and workers)"]
        DJ["django<br/>API + WebSocket :8080"]
        WK[django-worker]
        CW[django-captures-worker]
        RW[django-registrations-worker]
        HW[django-heartbeat-worker]
        TS["training-scheduler<br/>(mounts docker.sock)"]
        FE["frontend<br/>:5173"]
        GF["grafana<br/>:3000"]
    end
    subgraph Demo["--profile demo"]
        EC["edge-cpu<br/>runs models/ on media/demo.mp4"]
    end
    subgraph GPU["--profile gpu / prod / dev (NVIDIA)"]
        TR["triton"]
        DS["deepstream / deepstream-dev"]
        RTSP["rtsp-relay, rtsp-file-streamer (dev)"]
    end
    MIG --> PG
    EC --> MQ
    DS --> MQ
    DS --> TR
    WK & CW & RW & HW --> MQ
    WK & DJ --> PG
    WK --> RD --> DJ
    FE --> DJ
    GF --> PG
```

| Command | Starts |
|---|---|
| `docker compose up` | The backend, console and Grafana. No GPU needed |
| `docker compose --profile demo up` | Adds the CPU edge node on the demo clip |
| `--profile gpu` | Adds Triton |
| `--profile dev` | Adds the DeepStream development node, an RTSP relay and a file streamer |
| `--profile prod` | The DeepStream node and Triton for a real site |

Settings come from environment variables with working defaults (see `.env.example`).
`EDGE_SOURCE`, `EDGE_CAMERA_ID` and `EDGE_MODEL` point the demo edge node at another camera or
model without editing the file.

## 11. How it is tested

Three layers. The unit tests need only Python. The system tests start the real stack in Docker
and drive it from outside, as a user or an edge node would.

```mermaid
flowchart LR
    subgraph Unit["Unit tests (54, about 5 s)"]
        U1["Django: analytics maths,<br/>ingest, alerts"]
        U2["Edge: decode, NMS,<br/>tracker, events"]
        U3["Training: Open Images filtering,<br/>sampling, report timing"]
    end
    subgraph SIT["System tests (81): docker-compose.test.yml"]
        direction TB
        RUN["Runner container<br/>pytest + Playwright Chromium"]
        subgraph Stack["Stack under test"]
            S_FE["frontend<br/>(production build)"]
            S_DJ["django<br/>EVA_TEST_MODE=1"]
            S_WK[django-worker]
            S_MQ[(rabbitmq)]
            S_PG[("postgres<br/>(tmpfs)")]
            S_RD[(redis)]
        end
        RUN -- "browser" --> S_FE
        RUN -- "HTTP: seed, reset, API checks" --> S_DJ
        RUN -- "AMQP: publish like an edge node" --> S_MQ
    end
    CI["GitHub Actions:<br/>one job per layer and tier"] --> Unit
    CI --> SIT
```

| Tier | Tests | Proves |
|---|---|---|
| integration | 18 | The API's numbers on real Postgres; events through RabbitMQ to the database |
| e2e | 30 | Every dashboard feature in a real browser, live updates and alerts |
| visual | 7 | Pixel comparison against approved screenshots at three screen sizes |
| a11y | 20 | WCAG 2.1 AA (axe-core), keyboard use, focus, target size, 320 px width |
| perf | 6 | API latency on 40k events, ingest rate, page load time |

Seeded data is pinned to a fixed time with a fixed random seed, so numbers and screenshots are
the same on every run. The same seeded stack produces the README's screenshots
(`./tests/run-sit.sh --tier docs`). More in [testing.md](testing.md).

## 12. Design decisions

| Decision | Why | Cost |
|---|---|---|
| **Send events, not video** | An event is about 300 bytes; video is megabits per second. Sites with poor connections work, and footage never leaves the site | You can't re-run a new model on old footage from the backend |
| **RabbitMQ fanout exchange** for events | Edge nodes publish without knowing who listens. Adding a consumer (an archive, a second worker) needs no edge change. Durable queues ride out a backend restart | One more service to run, compared with posting to HTTP |
| **One ingest function** for every way in | The consumer, the test endpoint and the unit tests can't drift apart | None worth noting |
| **Count objects, not events** | "How many rabbits?" is the question. Raw events double-count every animal | The tracker's quality decides the count's quality (see section 4) |
| **CPU edge node in Python with ONNX Runtime** | Runs on any machine, so the whole system can be demonstrated and tested without a GPU. No PyTorch, so the image is small | Slower than TensorRT on a GPU. The DeepStream path is meant for that |
| **Simple IoU tracker** instead of a Kalman or appearance tracker | Animals and cars move a little between frames, so overlap is enough. About 100 lines, fully unit-tested | Over-counts when an animal is hidden for more than about a second |
| **Open Images instead of COCO** | COCO has no rabbit class. One source keeps the box-drawing style consistent across all four classes | Its photos are cleaner than security footage, so expect a gap on real cameras |
| **Ship the small model** (YOLO11n, 416 px) | Real time on a CPU at 26 ms per frame | 5 points of mAP@50 below the larger model, mostly on small cars |
| **State in the URL** on the dashboard | Shareable, bookmarkable views; the back button works; tests can deep-link | Long URLs |
| **Hand-written SVG charts** | Fixed class colours, keyboard reading and table views were needed, and are hard to bolt onto a chart library | More code to maintain |
| **Plain string camera ids on events** | Unknown cameras can report; deleting a camera keeps its history | No database-level check that a camera exists |

## 13. Scaling and limits

* **API latency.** The summary endpoint runs one aggregate per class and per camera. On a week
  of dense data (about 40k events) its p95 is about 300 ms (`tests/perf`). Past a few million
  events it needs a rollup table (per minute, camera and class) written by the worker.
* **Ingest rate.** One worker handles about 160 events per second, because it runs an alert-rule
  query per message. Run more workers on the same queue, or batch inserts, for busier sites.
* **Edge throughput.** YOLO11n at 416 px takes about 26 ms per frame on a 4-vCPU machine, so one
  CPU node handles one camera at 15 to 30 fps, or about four cameras with `--stride 4`.
* **Time zones.** Everything is UTC; there is no per-site time zone yet.
* **Security.** There is no API login, and camera passwords are stored in plain text. Fine on a
  private network, not on the internet. The full list is in [known-issues.md](known-issues.md).
