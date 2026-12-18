# Edge Vision Analytics

Edge Vision Analytics watches cameras for **rabbits, cars, cats and dogs** and shows you what
they do over time. You can:

- run a detector on a camera, a video file or a webcam, on an ordinary CPU, and have it report each animal or vehicle as it arrives and leaves;
- see the counts on a dashboard: objects over time, by class, by hour of day and by camera, plus a live feed;
- filter by time range, camera and class, and share or bookmark the exact view as a link;
- get alerts, such as "two rabbits in the garden within ten minutes";
- train the detector again from public data, or fine-tune it on frames from your own cameras.

The detector is YOLO11 fine-tuned on Open Images. It runs at the edge with ONNX Runtime and
publishes events over RabbitMQ. A Django + React console stores them and turns them into a
live dashboard. Everything runs in Docker; a GPU is not needed.

![The Overview dashboard with a week of data](docs/images/manual/01-overview.png)

<!-- RESULTS:START -->
| | |
|---|---|
| **Model** | Shipped: YOLO11n at 416 px, **0.888 mAP@50** / 0.732 mAP@50-95 on 594 held-out Open Images test images, 26 ms per frame on a CPU. GPU reference: YOLO11s at 640 px, **0.940** / 0.805 |
| **Runs on** | Any CPU (ONNX Runtime, no PyTorch). A DeepStream/Triton path for NVIDIA GPUs is started but [not finished](docs/known-issues.md#the-deepstream-node-publishes-no-detection-events) |
| **Stack** | Python, Django REST + Channels, RabbitMQ, Postgres, Redis, React + TypeScript, Docker |
| **Tests** | 54 unit tests and 81 system tests (integration, e2e, visual, accessibility, performance), all in CI |
<!-- RESULTS:END -->

### What this project covers

| Area | What was built | Read more |
|---|---|---|
| Machine learning | A rabbit, car, cat and dog detector trained from Open Images (COCO has no rabbits), evaluated on held-out data, exported to ONNX; a CPU model and a larger GPU model compared | [Training](#training-a-model), [results](#model-results) |
| Edge computing | A dependency-light edge node: ONNX inference, NMS, an IoU tracker with a state machine, line counting, reconnects | [Edge node](docs/architecture.md#3-inside-the-edge-node) |
| Distributed systems | Events over a RabbitMQ fanout exchange, at-least-once delivery, live updates over WebSockets | [The life of one detection](docs/architecture.md#2-the-life-of-one-detection) |
| Backend | Django REST and Channels; analytics that count objects rather than events; alert rules | [Backend](docs/architecture.md#5-the-backend-ingest-storage-live-updates-and-alerts) |
| Frontend and data visualisation | A React dashboard with shareable views, keyboard-readable charts and table views | [The dashboard](docs/architecture.md#7-the-dashboard) |
| Testing | 54 unit tests; 81 system tests in Docker across integration, browser, visual, accessibility and performance tiers; CI | [Testing](docs/architecture.md#11-how-it-is-tested) |
| Documentation | Architecture with 13 diagrams, design decisions with their costs, an acceptance test, known issues | [Architecture](docs/architecture.md) |

## Contents

Click a heading below to expand it.

- [Install](#install)
- [Quick start](#quick-start)
- [Manual: the dashboard](#manual-the-dashboard)
- [Manual: the edge node](#manual-the-edge-node)
- [Training a model](#training-a-model)
- [Model results](#model-results)
- [How it fits together](#how-it-fits-together)
- [Troubleshooting](#troubleshooting)
- [Building and testing](#building-and-testing)
- [What is and isn't verified](#what-is-and-isnt-verified)
- [Licence](#licence)

## Install

<details>
<summary>How to install and start Edge Vision Analytics</summary>

You need Docker with Compose v2 (Docker Desktop on Windows or macOS, or Docker Engine on
Linux) and about 6 GB of disk space for the images. A GPU is **not** needed.

1. Get the code:

   ```bash
   git clone https://github.com/carlin54/edge-vision-analytics
   cd edge-vision-analytics
   ```
2. Build and start it, with the demo camera:

   ```bash
   docker compose --profile demo up -d --build
   ```

   The first build takes a few minutes. Later starts take seconds.
3. Open **http://localhost:5173**. The console opens on the Overview.

| Address | What it is |
|---|---|
| http://localhost:5173 | The console |
| http://localhost:8080/api/ | The REST API (browsable) |
| http://localhost:3000 | Grafana |
| http://localhost:15672 | RabbitMQ management (guest / guest) |

The containers in the `demo` profile:

| Container | What it does |
|---|---|
| `postgres`, `rabbitmq`, `redis` | Storage, the event bus and the WebSocket layer |
| `migrate` | Creates or updates the database tables, then exits |
| `django` | The API and WebSocket server (port 8080) |
| `django-worker` | Takes events off RabbitMQ, stores them, pushes them to browsers and checks alert rules |
| `edge-cpu` | A CPU edge node. In the demo it runs the shipped model on `media/demo.mp4` as camera `garden` |
| `frontend` | The console (port 5173) |
| `grafana` | Operations dashboards on the same database |

To check an installation, run:

```bash
docker compose --profile demo ps          # every service "running" or "healthy"; migrate "exited (0)"
curl -s "localhost:8080/api/events/summary/?range=1h" | head -c 300
```

The second command prints JSON with `"totals"`. After about 30 seconds, `objects` is above 0,
because the demo camera is reporting.

To stop: `docker compose --profile demo down`. Add `-v` to delete the database too.

</details>

## Quick start

1. Start it: `docker compose --profile demo up -d --build`, then open http://localhost:5173.
2. Watch **Live detections** on the Overview. Within about 30 seconds the demo camera reports a rabbit, then a car, a cat and a dog. These are real detections by the shipped model on Open Images test photos ([credits](media/ATTRIBUTION.md)).
3. Give the charts a week of history to show:

   ```bash
   docker compose run --rm django python manage.py seed_demo_events --hours 168
   ```

   This history is **synthetic**: simulated events across four cameras, with daily patterns. It is for trying the dashboard, not model output.
4. Click **7d**, choose camera **garden**, and untick everything but **rabbit**. The address bar now holds that view; copy it to share it.
5. Create the example alert, then send it two rabbits:

   ```bash
   curl -X POST localhost:8080/api/alerts/ -H 'Content-Type: application/json' -d @examples/alerts/rabbits-in-garden.json
   pip install pika
   python examples/events/publish_event.py --camera garden --cls rabbit
   python examples/events/publish_event.py --camera garden --cls rabbit
   ```

   Open **Alerts**: the rule shows two triggers (the demo camera's own rabbit may add a third).

## Manual: the dashboard

The screenshots below are made by a script (`./tests/run-sit.sh --tier docs`) that drives the
real console with the same seeded data that `seed_demo_events` gives you. The live and alert
pictures come from events published to RabbitMQ, the same way an edge node publishes them.

<details>
<summary>How to read the Overview</summary>

The Overview is the main page. From top to bottom:

1. **Filters**: time range, camera and classes. See the next section.
2. **Key numbers**:

   ![Key numbers](docs/images/manual/02-key-numbers.png)

   - *Objects seen*: distinct animals and vehicles that were tracked. One cat walking through is one object.
   - *Events*: the raw messages behind them (each object has an *entered* and an *exited* event, and line crossings if a line is set).
   - *Active cameras*: how many cameras reported in the window, and the busiest one.
   - *Busiest hour*: the hour of the day (UTC) with the most objects.
3. **Objects over time**: one line per class, named at the end of the line. Buckets are per minute for 1h and 6h, per hour for 24h and per day for 7d.
4. **By class**, **Time of day**, **Live detections** and **By camera**: see below.

Colours are fixed per class: rabbit blue, car orange, cat green, dog yellow. They don't change
when you hide a class. Every chart also names its classes in text, so colour is never the only
cue.

</details>

<details>
<summary>How to filter, and share a view</summary>

![The filters](docs/images/manual/03-filters.png)

- **1h / 6h / 24h / 7d** sets the window, ending now.
- **Camera** limits the whole page to one camera. Clicking a camera's name in **By camera** does the same.
- The **class checkboxes** show or hide classes. Untick all but one for a single-class view.

Every filter is kept in the address bar, so you can bookmark a view or send it to someone.
For example, rabbits in the garden over the last week:

```
http://localhost:5173/overview?range=7d&camera=garden&cls=rabbit
```

![Filtered to rabbits in the garden](docs/images/manual/09-filtered-garden-rabbits.png)

**To freeze a window**, add `until=`, for example to compare yesterday morning with today:

```
http://localhost:5173/overview?range=6h&until=2026-12-12T09:00:00Z
```

A frozen page says *Showing data up to …*, doesn't refresh, and pauses the live feed. Click
**Show live** to go back. Without `until`, the page refreshes every 15 seconds.

</details>

<details>
<summary>How to read exact values from a chart</summary>

**Hover** over *Objects over time* to see every class's count at that time. With the
keyboard, **Tab** to the chart and use **←** and **→**.

![Reading the chart with the keyboard](docs/images/manual/04-chart-tooltip.png)

**Show table** swaps the chart for the same numbers as a table, for copying or for a screen
reader. **Show chart** swaps back.

![The same data as a table](docs/images/manual/05-table-view.png)

*Time of day* works the same way: Tab to it and use ← → to read each hour.

</details>

<details>
<summary>What "By class", "Time of day" and "By camera" show</summary>

**By class** shows objects per class, with the event count and the detector's mean confidence
under each bar.

![By class](docs/images/manual/06-by-class.png)

**Time of day** adds up objects per hour of the day over the whole window. In the demo data,
cars peak at rush hour and rabbits at dawn and dusk.

![Time of day](docs/images/manual/07-time-of-day.png)

**By camera** breaks each camera down by class. Click a camera's name to filter the page to it.

![By camera](docs/images/manual/08-by-camera.png)

</details>

<details>
<summary>How to watch detections live</summary>

**Live detections** lists events as they arrive, over a WebSocket, newest first: the class,
what happened (entered, exited, crossed the line), the camera and the detector's confidence.
The header says *Live updates on.* while connected.

![The live feed](docs/images/manual/10-live-feed.png)

The rest of the page catches up at its next refresh (every 15 seconds).

</details>

<details>
<summary>How the counting works, and how not to misread it</summary>

- **Objects, not events.** One cat walking through gives 2 events and 1 object. The headline counts objects.
- **Chart buckets can add up to more than *Objects seen*.** A rabbit that stays from 07:55 to 08:10 is counted in the 07:00 and the 08:00 bucket, because it was there in both. The headline counts it once.
- **A broken track counts twice.** If an animal is hidden for more than about a second (15 frames) and comes back, it gets a new track and is counted again. Busy scenes with a lot of hiding over-count.
- **Times are UTC.**
- **Confidence** is the detector's score (0 to 1) for the best frame of each track. A low average for one camera usually means a hard scene (night, distance, an odd angle). That camera needs its own training frames; see [Training a model](#training-a-model).

</details>

<details>
<summary>How to set up an alert</summary>

An alert rule fires when enough matching events happen within a time window.

1. Open **Alerts** and click **New alert rule**.
2. Fill in the form and click **Create rule**:

   ![A new alert rule](docs/images/manual/11-alert-form.png)

   | Field | Meaning |
   |---|---|
   | Rule name | Shown in the list and in live alerts |
   | When | *Object entered*, *Object exited* or *Line crossing* (needs a line on the edge node) |
   | Class | One class, or *Any class* |
   | Camera ID | One camera, or blank for any |
   | At least this many events, Within (seconds) | The threshold: for example 2 within 600 |
3. When the rule fires, it appears under **Live alerts** at once. Click the rule to see its **trigger history**.

   ![A rule that has fired](docs/images/manual/12-alert-triggered.png)

Only events that match the rule's class and camera count toward its threshold. Once the
threshold is reached, **every** further matching event in the window fires again (in the
picture, the 2nd and the 3rd rabbit both fired). There is no cool-down yet; see
[known issues](docs/known-issues.md#analytics).

The same rule through the API, from [`examples/alerts/rabbits-in-garden.json`](examples/alerts/rabbits-in-garden.json):

```bash
curl -X POST localhost:8080/api/alerts/ -H 'Content-Type: application/json' -d @examples/alerts/rabbits-in-garden.json
curl localhost:8080/api/alerts/1/triggers/
```

Programs can also listen on `ws://localhost:8080/ws/alerts/`. Each message holds the rule,
the count, the event type, the camera and the class.

</details>

<details>
<summary>What an empty dashboard means</summary>

![No detections in this window](docs/images/manual/13-empty-state.png)

*No detections in this window* means nothing was stored for that window, camera and class
selection. Try a wider range, check that an edge node is running (`docker compose logs
edge-cpu`), or add demo history (see [Quick start](#quick-start)).

</details>

<details>
<summary>How to use Grafana</summary>

Grafana (http://localhost:3000) has ready-made dashboards on the same database: System
Overview, General Detection, Vehicles, People and Device Health. They suit operations work,
such as device health and raw event rates. The Overview in the console is the place to look at
detections. Anyone can view the dashboards without signing in. To edit them, sign in as `admin`
with the password in `GF_SECURITY_ADMIN_PASSWORD` (default `admin`: change it before exposing
Grafana; see [known issues](docs/known-issues.md#security-fine-for-a-demo-not-for-deployment)).

</details>

## Manual: the edge node

The edge node (`services/edge`) is what looks at the video. It runs the detector on each
frame, follows each object from frame to frame, and sends an event when an object appears,
leaves, or crosses a counting line. It needs only Python, OpenCV and ONNX Runtime, so it runs
on a laptop, a small PC or a Raspberry Pi-class board.

<details>
<summary>How to run the detector on a video file</summary>

With Docker (no Python setup), writing events to a file:

```bash
docker compose build edge-cpu
docker run --rm -v "$PWD/models:/models:ro" -v "$PWD/media:/media:ro" -v "$PWD:/out" \
  edge-vision-analytics-edge-cpu \
  --model /models/eva-yolo11n-416.onnx --source /media/demo.mp4 --camera-id garden --jsonl /out/events.jsonl
```

Or with Python:

```bash
cd services/edge
pip install -r requirements.txt
python -m eva_edge.run --model ../../models/eva-yolo11n-416.onnx --source ../../media/demo.mp4 --camera-id garden
```

Without `--jsonl` or `--amqp-url`, events are printed one JSON object per line. This is the
real output for the demo clip (a 48-second clip, processed in 13 seconds on a 4-vCPU machine):

```
INFO eva_edge Opened /media/demo.mp4 at 15.0 fps
INFO eva_edge Published 24 events
```

The 24 events are 12 objects (3 per class), each entering and leaving. The whole file is
[`examples/events/demo-run.jsonl`](examples/events/demo-run.jsonl). Its first event:

```json
{"device_id": "edge-cpu-1", "camera_id": "garden", "event_type": "object_entered", "class": "rabbit",
 "tracker_id": "garden-203fb-1", "score": 0.917, "ts": "2026-12-13T03:21:31.893563+00:00",
 "bbox": {"x": 0.5374, "y": 0.1157, "w": 0.3243, "h": 0.8478},
 "attrs": {"model": "eva-yolo11n-416.onnx", "stream_s": 0.07}}
```

To check the result against the known contents of the clip:

```bash
python training/eval_demo_clip.py events.jsonl
```

```
{
 "shots": 12,
 "detected": 12,
 "false_objects": 0,
 ...
```

</details>

<details>
<summary>How to connect a camera</summary>

Any source OpenCV can open works: an `rtsp://` or `http://` stream, a video file, or a webcam
number (`0` for the first webcam).

To feed the dashboard from your own camera instead of the demo clip, set the source and name
when starting the stack:

```bash
EDGE_SOURCE='rtsp://user:pass@192.168.1.50:554/stream1' EDGE_CAMERA_ID=driveway \
  docker compose --profile demo up -d edge-cpu
```

To run more than one camera, start one edge node per camera, each with its own `--camera-id`:

```bash
docker compose --profile demo run -d --rm edge-cpu \
  --model=/models/eva-yolo11n-416.onnx --source=rtsp://192.168.1.51/stream1 --camera-id=backyard \
  --amqp-url=amqp://guest:guest@rabbitmq:5672/%2F --stride=2
```

A webcam, from Python, printing events:

```bash
python -m eva_edge.run --model ../../models/eva-yolo11n-416.onnx --source 0 --camera-id desk
```

If a stream drops, the edge node reconnects every 2 seconds until it comes back. Stop it with
Ctrl-C (or `docker stop`); it reports the objects still in view as exited before closing.

</details>

<details>
<summary>How to count things crossing a line</summary>

Add `--line x1,y1,x2,y2`, in fractions of the frame from the top-left corner. For example a
vertical line down the middle is `--line 0.5,0,0.5,1`, and a horizontal line across the lower
third is `--line 0,0.66,1,0.66`.

Each time a tracked object's centre crosses the line, the node sends a `line_crossing` event
with `"direction": "in"` or `"out"` in `attrs`. Which way is *in* depends on the order of the
two points: with `0.5,0,0.5,1` (drawn top to bottom), moving right to left is *in*; with
`0,0.66,1,0.66` (drawn left to right), moving downwards is *in*. Swap the points to swap the
directions.

</details>

<details>
<summary>All edge node options</summary>

| Option | Meaning | Default |
|---|---|---|
| `--model` | The ONNX model, as exported by `training/train.py` | required |
| `--source` | Video file, `rtsp://` / `http://` URL, or webcam number | required |
| `--camera-id` | The camera's name on the dashboard | required |
| `--device-id` | The edge device's name | `edge-cpu-1` |
| `--conf` | Detection threshold, 0 to 1. Raise it to cut false alarms, lower it to catch more | `0.4` |
| `--classes` | Report only these classes, comma-separated | `rabbit,car,cat,dog` |
| `--line x1,y1,x2,y2` | Counting line, in fractions of the frame | none |
| `--stride N` | Run the model on every Nth frame. 2 halves the CPU use | `1` |
| `--realtime` | Play files at their own speed, as a camera would | off |
| `--loop` | Play a file forever (demo mode) | off |
| `--amqp-url` | Publish to RabbitMQ | print to the screen |
| `--jsonl FILE` | Append events to a file | print to the screen |
| `--threads N` | ONNX Runtime threads (0 lets it choose) | `0` |
| `--names` | Class names, if the model file has none | from the model |

</details>

<details>
<summary>The event format, and sending events from your own code</summary>

Anything that publishes this JSON to the RabbitMQ fanout exchange `deepstream.events` is an
edge node as far as the platform is concerned.

| Field | Meaning |
|---|---|
| `camera_id`, `device_id` | Where it was seen, and by which device |
| `event_type` | `object_entered`, `object_exited` or `line_crossing` |
| `class` | `rabbit`, `car`, `cat` or `dog` |
| `tracker_id` | Unique per object. The dashboard counts distinct `(camera_id, tracker_id)` pairs as objects |
| `score` | Detector confidence, 0 to 1 |
| `ts` | When, ISO 8601 with a time zone |
| `bbox` | `x`, `y`, `w`, `h` in fractions of the frame |
| `attrs` | Extras: `model`, `dwell_s` (on exit), `direction` (on line crossings), `stream_s` (position in a video file) |

[`examples/events/publish_event.py`](examples/events/publish_event.py) publishes one event.
Use it to test a deployment or as a template for your own detector:

```bash
pip install pika
python examples/events/publish_event.py --camera garden --cls cat --event object_entered
```

</details>

## Training a model

The detector is trained from public data with the scripts in [`training/`](training/README.md).
Training is repeatable: the same seed gives the same images and labels, and every number in
these docs comes from the `report.json` that `train.py` writes.

<details>
<summary>How to set up for training</summary>

You need Python 3.10 or newer and about 3 GB of disk space for the data.

**CPU only** (any machine):

```bash
cd training
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**NVIDIA GPU** (Linux, or Windows through WSL 2): install the CUDA build of PyTorch **first**,
then the rest. Take the install command for your CUDA version from
[pytorch.org](https://pytorch.org/get-started/locally/); for example:

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
pip install -r requirements.txt
python -c "import torch; print(torch.cuda.is_available())"    # must print True
```

On **WSL**, keep the repository inside the Linux file system (`~/git/...`, not `/mnt/c/...`),
which is several times faster for loading images. WSL gets half of the PC's memory by default;
training with 4 data-loader workers needs about 8 GB of it. If other work in WSL needs memory
too, raise the cap in `C:\Users\<you>\.wslconfig`:

```ini
[wsl2]
memory=24GB
```

then run `wsl --shutdown` from Windows and reopen WSL.

Run `make test` to check the dataset and report code (11 tests, under a second).

</details>

<details>
<summary>Example 1: reproduce the shipped model on a CPU</summary>

```bash
cd training
make data      # download ~3,150 train, 512 val and 594 test images from Open Images
make train     # YOLO11n, 416 px, 30 epochs
```

`make data` streams the Open Images box lists, keeps the images that contain the four
classes, and samples about 800 per class. It took 2 minutes 20 seconds:

```
INFO validation: 7068 candidate images, 512 sampled
INFO test: 21285 candidate images, 594 sampled
INFO Streaming .../oidv6-train-annotations-bbox.csv (this is large for train; it is filtered on the fly)
INFO   293574 matching boxes in 80s
INFO train: 123137 candidate images, 3150 sampled
```

It writes `data/oi4/` with `images/`, `labels/` (YOLO format), `data.yaml` and
`dataset_card.json` (the counts per class and split, and the seed).

`make train` fine-tunes from the COCO-trained YOLO11n weights. On a 4-vCPU machine with no GPU
it took **125 minutes**. Ultralytics prints a line per epoch; validation mAP@50 went from 0.595
after the first epoch to 0.868 by epoch 18 and finished at 0.890. When training ends,
`train.py` also:

1. evaluates the best weights on **val** and on the held-out **test** split;
2. exports `best.onnx`;
3. times the ONNX model on the CPU (50 runs);
4. writes everything to `runs/oi4-yolo11n-416/report.json`.

The parts of `report.json` you will look at most
([the full file](models/eva-yolo11n-416.report.json)):

```json
"test": {"precision": 0.880, "recall": 0.823, "mAP50": 0.888, "mAP50_95": 0.732, "per_class": {...}},
"onnx": {"size_mb": 10.57, "cpu_latency": {"median_ms": 26.18, "p90_ms": 44.24, "runs": 50}},
"train_minutes": 125.2
```

The run folder also has the training curves (`results.png`), the confusion matrix and example
predictions; they are shown in [training/README.md](training/README.md#results).

</details>

<details>
<summary>Example 2: a larger, more accurate model on a GPU</summary>

```bash
cd training
make train-gpu     # downloads ~2,500 images per class, then YOLO11s at 640 px for up to 100 epochs
```

This uses about 8,200 training images, a model about 3 times larger, and full 640 px input. It
stops early if validation mAP doesn't improve for 20 epochs. On an RTX 3080 an epoch takes
about 95 seconds, so about 2.5 hours in all with 4 data-loader workers. If the machine is short of memory, run
`train.py` directly with fewer `--workers`: slower, but it finishes.

To carry on after an interruption (a crash, a power cut, running out of memory), run the same
`train.py` command with `--resume` added. It continues from `weights/last.pt`, and the training
time in `report.json` adds up every part of the run.

**What this gave on an RTX 3080** (Windows, WSL 2 with a 16 GB memory cap):

- 8,186 training images. All 100 epochs ran (early stopping never triggered), using about 7.6 GB of GPU memory.
- **264 minutes** of training. It took about 6 hours on the clock, because other heavy jobs in WSL kept running it out of memory: it was stopped and resumed 12 times, with 1 data-loader worker instead of 4.
- Test split (594 images): **mAP@50 0.940, mAP@50-95 0.805**, precision 0.951, recall 0.879. Car recall went from 0.69 to 0.79.

| Class (test) | Precision | Recall | mAP@50 | mAP@50-95 |
|---|---|---|---|---|
| rabbit | 0.985 | 0.879 | 0.956 | 0.818 |
| car | 0.905 | 0.788 | 0.877 | 0.708 |
| cat | 0.964 | 0.910 | 0.965 | 0.847 |
| dog | 0.949 | 0.939 | 0.963 | 0.848 |
| **all** | **0.951** | **0.879** | **0.940** | **0.805** |

The full numbers are in [`models/eva-yolo11s-640.report.json`](models/eva-yolo11s-640.report.json).
See [Model results](#model-results) for how it compares with the shipped model, and why it isn't
the one shipped.

<!-- GPU-RESULTS -->

</details>

<details>
<summary>Example 3: a five-minute smoke test of the whole pipeline</summary>

Before a long run, check that everything works end to end on a small slice:

```bash
python download_openimages.py --out data/smoke --train-per-class 50 --val-per-class 20 --test-per-class 20
python train.py --data data/smoke/data.yaml --epochs 2 --imgsz 320 --name smoke
```

The numbers from a run this small mean nothing. What matters is that it ends with a
`runs/smoke/report.json` and a `best.onnx`, which the edge node can load:

```bash
python -m eva_edge.run --model ../training/runs/smoke/weights/best.onnx --source ../../media/demo.mp4 --camera-id test
```

(run from `services/edge`).

</details>

<details>
<summary>Example 4: fine-tune on frames from your own cameras</summary>

Open Images photos are mostly daylight, eye-level and well framed. Security cameras are often
high up, low resolution and infrared at night, so expect the shipped model to do worse there.
The fix is a few hundred labelled frames from your own cameras.

1. **Collect frames.** Either save frames from your recordings, or turn on capture for a device on the **Devices** page: the platform then saves frames of low-confidence tracks under **Captures**.
2. **Label them** in YOLO format: one `.txt` per image, one line per box, `<class> <cx> <cy> <w> <h>` with all values from 0 to 1 and classes numbered `0 rabbit, 1 car, 2 cat, 3 dog`. Use any labelling tool that saves YOLO format. (The console's **Datasets & Annotation** page has a box editor, but its export has not been tested with this training script.)
3. Put them under `training/data/my-cameras/images/{train,val}` and `labels/{train,val}`. Keep at least 20% for val.
4. Copy [`examples/training/my-cameras.yaml`](examples/training/my-cameras.yaml), set its `path` to your `training` folder, and fine-tune from the model you have:

   ```bash
   python train.py --data my-cameras.yaml --model runs/oi4-yolo11n-416/weights/best.pt \
     --epochs 20 --imgsz 416 --name my-cameras
   ```

The example file trains on the public images **and** yours, so the model doesn't forget what
it knew; validates on **your** frames, since that's the number that matters; and tests on the
public test split, to catch a regression.

</details>

<details>
<summary>How to put a new model into use</summary>

1. Copy the ONNX file into `models/`, for example `models/my-cameras.onnx`. The class names travel inside the ONNX file, so nothing else needs changing.
2. Start the edge node with it:

   ```bash
   EDGE_MODEL=my-cameras.onnx docker compose --profile demo up -d edge-cpu
   ```
3. Every event carries the model's file name in `attrs.model`, so you can compare old and new on the same camera.

Check a new model on the demo clip first (`eval_demo_clip.py`, above). The shipped model
detects 12 of 12 shots with no extra objects.

</details>

<details>
<summary>Why Open Images, and the data's licences</summary>

COCO, the usual training set, has cars, cats and dogs but **no rabbits**. Open Images V7 has
all four with human-drawn boxes, so one source gives consistent labelling. Images of groups
("a crowd of cars" in one box) and drawings, toys and cartoons are left out, and each class is
capped so cars don't swamp the set. The reasons for each choice are in
[training/README.md](training/README.md#why-these-choices).

- Open Images annotations: © Google LLC, CC BY 4.0.
- Open Images images: each has its own licence (CC BY 2.0 on Flickr). They are downloaded when you train and are **not** in this repository. The 12 photos in the demo clip are credited in [`media/ATTRIBUTION.md`](media/ATTRIBUTION.md).
- The YOLO11 base weights and the Ultralytics library are AGPL-3.0, and models fine-tuned from them carry that licence.

</details>

## Model results

<details open>
<summary>The shipped model: <code>models/eva-yolo11n-416.onnx</code></summary>

<!-- MODEL-RESULTS:START -->
YOLO11n fine-tuned from COCO weights, for 30 epochs at 416 px on 3,150 Open Images train
images (about 800 per class), on a 4-vCPU cloud VM with **no GPU** (125 minutes). Evaluated on
**594 held-out Open Images test images**, which were never used in training or to choose the
model.

| Class | Precision | Recall | mAP@50 | mAP@50-95 |
|---|---|---|---|---|
| rabbit | 0.912 | 0.879 | 0.930 | 0.755 |
| car | 0.870 | 0.689 | 0.790 | 0.618 |
| cat | 0.877 | 0.856 | 0.911 | 0.775 |
| dog | 0.859 | 0.867 | 0.922 | 0.778 |
| **all** | **0.879** | **0.823** | **0.888** | **0.732** |

- **Speed:** 26 ms median per frame (p90 44 ms) with ONNX Runtime on the same VM. The file is 10.6 MB.
- **End to end:** on `media/demo.mp4` the edge node reported the right class for **12 of 12** shots, with no extra objects.
- **Validation split** (used for early stopping): mAP@50 0.890, mAP@50-95 0.732.

**How to read these numbers.** Open Images photos are mostly well lit and well framed. Expect
noticeably lower accuracy on high-angle, low-resolution or night-time security footage until the
model is fine-tuned on frames from those cameras ([Example 4](#training-a-model)). **Car recall
is the weak spot (0.69):** test images often have many small, distant or partly hidden cars, which
a small model at 416 px misses. The 12-shot demo clip has one clear subject per shot; it shows
that the pipeline works end to end, and is not a benchmark.

![The shipped model running live on the demo clip](docs/images/demo-live.png)
<!-- MODEL-RESULTS:END -->

</details>

<details open>
<summary>The GPU reference model, and why it isn't the one shipped</summary>

YOLO11s at 640 px, trained on an RTX 3080 ([Example 2](#training-a-model)). Both models are
tested on the same 594 held-out images.

| | Shipped: YOLO11n, 416 px | GPU reference: YOLO11s, 640 px |
|---|---|---|
| Training images | 3,150 | 8,186 |
| Trained on | 4-vCPU cloud VM, 125 min | RTX 3080, 264 min |
| Test mAP@50 | 0.888 | **0.940** |
| Test mAP@50-95 | 0.732 | **0.805** |
| Car recall | 0.689 | **0.788** |
| Model file | **10.6 MB** | 37.9 MB |
| Compute per frame | **1x** | about 8x |
| CPU time per frame | **26 ms** (idle 4-vCPU VM) | 236 ms (desktop CPU, busy with other builds) |

The GPU model is clearly more accurate, most of all on cars: more pixels per car and more
training data. But it needs about 8 times the compute per frame (21.5 GFLOPs at 640 px, against
about 2.7 for YOLO11n at 416 px), which puts it out of real-time reach on the small CPUs this
edge node targets. The two CPU timings above come from different machines under different load,
so they show the order of magnitude, not an exact ratio.

So the shipped model stays YOLO11n. Use the GPU model where an NVIDIA GPU runs inference (the
DeepStream/Triton path, once its event publishing is written), or on a CPU with `--stride 4` or
more when accuracy matters more than catching fast movers. Its ONNX file (38 MB) is not in the
repository, to keep clones small; train it with `make train-gpu`.

</details>

## How it fits together

<details open>
<summary>Architecture</summary>

```mermaid
flowchart LR
    CAM[Camera / RTSP / file] --> EDGE["Edge node<br/>ONNX YOLO11 + IoU tracker"]
    EDGE -- "events (fanout)" --> MQ[(RabbitMQ)]
    MQ --> W[Event worker] --> PG[(Postgres)]
    W --> RD[(Redis)] --> API[Django API + WebSocket]
    PG --> API --> UI[React console]
    PG --> GF[Grafana]
    OI[Open Images] --> TR[training/] --> ONNX[ONNX model] --> EDGE
```

- **Edge.** `services/edge` turns per-frame detections into `object_entered`, `object_exited` and `line_crossing` events. `services/deepstream` is the GPU path (C++, Triton); its event publishing is not written yet.
- **Backend.** A worker takes events off RabbitMQ, stores them, pushes them to browsers over WebSocket and checks alert rules. The analytics endpoints (`/api/events/summary/`, `/timeseries/`, `/facets/`) count distinct tracked objects.
- **Console.** React and TypeScript. The Overview is new; the other pages (Cameras, Devices, Datasets, Training and so on) came with the original project.

[docs/architecture.md](docs/architecture.md) explains each part with its own diagram:

| Diagram | Shows |
|---|---|
| [The system at a glance](docs/architecture.md#1-the-system-at-a-glance) | Edge, bus, backend, console and training, and what each is built with |
| [The life of one detection](docs/architecture.md#2-the-life-of-one-detection) | A sequence diagram from camera frame to dashboard and alert |
| [Inside the edge node](docs/architecture.md#3-inside-the-edge-node) | Letterbox, ONNX, decoding, NMS, tracking, publishing |
| [Tracking and counting](docs/architecture.md#4-how-objects-are-tracked-and-counted) | The tracker's state machine, and how objects are counted |
| [The backend](docs/architecture.md#5-the-backend-ingest-storage-live-updates-and-alerts) | Ingest, storage, live updates and alert evaluation |
| [The data model](docs/architecture.md#6-the-data-model) | Every table and how they relate |
| [The dashboard](docs/architecture.md#7-the-dashboard) | How filters, queries, refreshes and the live feed fit together |
| [The control plane](docs/architecture.md#8-the-control-plane-devices-cameras-and-configuration) | Device registration, heartbeats, configuration, and captures feeding training |
| [Training](docs/architecture.md#9-training-a-model) | From the Open Images lists to an evaluated ONNX model |
| [Deployment](docs/architecture.md#10-deployment) | Every container, its port and its compose profile |
| [Testing](docs/architecture.md#11-how-it-is-tested) | The unit tests and the Dockerised system-test stack |

It ends with the [design decisions](docs/architecture.md#12-design-decisions), each with its
reason and its cost, and the [scaling limits](docs/architecture.md#13-scaling-and-limits).

</details>

## Troubleshooting

<details>
<summary>Common problems and fixes</summary>

| Problem | What to do |
|---|---|
| The Overview says *No detections in this window* | Check something is publishing: `docker compose logs edge-cpu django-worker`. Or add demo history ([Quick start](#quick-start)), or pick a wider range |
| *Connecting to live updates…* never changes | The browser can't reach the WebSocket at `ws://localhost:8080`. Check `docker compose ps django` |
| A red *Couldn't load analytics* banner | The API is down or failing: `docker compose logs django` |
| The edge node logs *RabbitMQ not ready* | Normal for the first seconds after starting. It retries for about 4 minutes, then exits |
| The edge node exits with *Cannot open source* | The file path or stream address is wrong, or the camera refuses the login. Try the address in VLC first |
| Counts look doubled | Two edge nodes are using the same `--camera-id` |
| Lots of false alarms | Raise `--conf` (try 0.5 or 0.6), and check *By class* for the class at fault |
| `docker compose up` complains about GPUs | You turned on the `gpu`, `dev` or `prod` profile on a machine without NVIDIA drivers. Use `--profile demo` |
| `make data` stops with a network error | Run it again. Finished images are kept and skipped |
| `torch.cuda.is_available()` prints `False` | You have the CPU build of PyTorch. Install the CUDA build first ([setup](#training-a-model)) |
| Training is killed with no error (WSL) | WSL ran out of memory. Use `--workers 4` or fewer, close other WSL work, or raise WSL's `memory=` cap |
| A new model reports the wrong class names | Its classes are in a different order. Keep `0 rabbit, 1 car, 2 cat, 3 dog` |

</details>

## Building and testing

<details>
<summary>How to build and test</summary>

```bash
# Unit tests: no services needed
(cd services/django && pytest)        # 26 tests: analytics, ingest, alerts
(cd services/edge && pytest)          # 17 tests: decoding, NMS, tracker, events
(cd training && pytest)               # 11 tests: Open Images filtering and sampling, training time

# System tests in Docker, exactly as CI runs them
./tests/run-sit.sh                    # every tier
./tests/run-sit.sh --tier e2e         # or integration, visual, a11y, perf
./tests/run-sit.sh --tier docs        # regenerate this README's screenshots

# Console development server against a running stack
cd services/frontend && npm ci && npm run dev
```

CI (`.github/workflows/ci.yml`) runs the unit tests, the console build, a check for missing
database migrations, and each system-test tier as its own job, with HTML reports.

The project layout, the test suites, and how to add a class or a page are in
[docs/DEVELOPING.md](docs/DEVELOPING.md). [docs/testing.md](docs/testing.md) describes each
test tier. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

</details>

## What is and isn't verified

<details>
<summary>What the tests cover, and what still needs checking by hand</summary>

- **Tested automatically, on every push:**
  - 54 unit tests for the analytics, ingest, alert, detector, tracker and dataset code.
  - 81 system tests against the real stack in Docker (Postgres, RabbitMQ, Redis, API, worker, built console): the API on real data, events going through RabbitMQ to the browser, 30 end-to-end browser tests, 7 pixel-compared screenshots, accessibility (axe-core WCAG 2.1 AA, keyboard use, 320 px width) and performance budgets.
- **Checked by hand (2026-12-13):**
  - Training and evaluating the shipped model on a CPU, from a fresh download.
  - Training and evaluating the GPU model on an RTX 3080 under WSL 2, including resuming after interruptions.
  - `docker compose --profile demo up` from clean, with the edge node's detections reaching the dashboard.
  - The edge node on the demo clip: 12 of 12 shots right.
- **Acceptance test:** [docs/UAT.md](docs/UAT.md) is a step-by-step check, from a clean install to alerts and training.
- **Not yet verified:**
  - A real RTSP camera. Streams are opened by OpenCV, the same code path as files, but no real camera was tested, and the reconnect logic has no automated test.
  - Running on Windows or macOS Docker Desktop. Everything was run on Linux.
  - A Raspberry Pi or Jetson.
  - Training examples 3 (smoke test) and 4 (your own cameras) have not been run end to end. They use the same scripts as examples 1 and 2 with other arguments.
- **Known limitations** ([full list](docs/known-issues.md)):
  - The GPU (DeepStream) node doesn't publish events.
  - The API has no login. Fine on your own network, not on the internet.
  - Times are UTC only.
  - Alert rules have no cool-down.

</details>

## Licence

Code: MIT (see `LICENSE`). The model is fine-tuned from Ultralytics YOLO11 weights, which are
AGPL-3.0, so the trained weights carry that licence. The training data is Open Images V7:
annotations CC BY 4.0, images under their own licences. Details are in
[training/README.md](training/README.md#licences).
