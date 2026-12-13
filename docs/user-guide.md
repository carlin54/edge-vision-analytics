# User guide

This guide covers running Edge Vision Analytics and reading the Overview
dashboard: what the rabbits, cars, cats and dogs on your cameras are doing,
and when.

* [1. Start it](#1-start-it)
* [2. Get data in](#2-get-data-in)
* [3. The Overview dashboard](#3-the-overview-dashboard)
* [4. Filtering and sharing a view](#4-filtering-and-sharing-a-view)
* [5. Reading the numbers correctly](#5-reading-the-numbers-correctly)
* [6. Adding your own camera](#6-adding-your-own-camera)
* [7. Alerts](#7-alerts)
* [8. Grafana](#8-grafana)
* [9. Troubleshooting](#9-troubleshooting)

## 1. Start it

You need Docker with Compose v2. A GPU is **not** needed.

```bash
git clone https://github.com/carlin54/edge-vision-analytics
cd edge-vision-analytics
docker compose --profile demo up -d --build
```

| Open | For |
|---|---|
| http://localhost:5173 | The web console (starts on **Overview**) |
| http://localhost:3000 | Grafana |
| http://localhost:15672 | RabbitMQ management (guest / guest) |
| http://localhost:8080/api/ | The REST API (browsable) |

The `demo` profile also starts **edge-cpu**. It runs the trained detector on
`media/demo.mp4`, a looping slideshow of Open Images test photos credited in
`media/ATTRIBUTION.md`, as camera `garden`. Detections reach the dashboard
within a few seconds.

To stop everything: `docker compose --profile demo down`. Add `-v` to also
delete the database.

## 2. Get data in

There are three ways, from most to least real:

1. **A real camera or video.** See [section 6](#6-adding-your-own-camera).
2. **The demo edge node** (`--profile demo`, above). These are real model
   detections on real photos.
3. **Synthetic history**, so the charts have a week of shape to show:

   ```bash
   docker compose run --rm django python manage.py seed_demo_events --hours 168
   ```

   This inserts about 6k simulated events across four cameras (`driveway`,
   `backyard`, `street`, `garden`), with time-of-day patterns: cars at rush
   hour, rabbits at dawn and dusk, cats at night. **It is not model output.**
   Add `--clear` to wipe existing events first.

## 3. The Overview dashboard

![Overview dashboard](images/overview.png)

From top to bottom:

* **Filters**: time range, camera and classes (see [section 4](#4-filtering-and-sharing-a-view)).
* **Key numbers**:
  * *Objects seen* counts distinct tracked animals and vehicles.
  * *Events* counts the raw enter, exit and line-crossing messages.
  * *Active cameras* shows how many cameras reported in the window, and which
    was busiest.
  * *Busiest hour* is the hour of day (UTC) with the most objects.
* **Objects over time**: one line per class, with the class name at the end
  of each line. Hover the chart, or Tab to it and use ← →, to read exact
  values for every class at that time.

  ![Chart tooltip](images/chart-tooltip.png)

  **Show table** swaps the chart for the same numbers as a table, which is
  useful for copying or with a screen reader.

  ![Table view](images/table-view.png)

* **By class**: objects per class, with event count and mean detector
  confidence underneath.
* **Time of day**: objects per hour of day, added up over the whole window.
  It is focusable too; use ← → to read each hour.
* **Live detections**: the latest events as they arrive over WebSocket.

  ![Live feed](images/live-feed.png)

* **By camera**: a class breakdown per camera. Click a camera name to filter
  the whole page to it.

Colours are fixed per class: rabbit is blue, car orange, cat green and dog
yellow. They don't change when you hide a class, so you never have to
re-learn the legend. Every chart also shows its labels as text, so colour is
never the only cue.

## 4. Filtering and sharing a view

![Filters](images/filters.png)

* **1h / 6h / 24h / 7d** sets the window, ending now. Buckets are per minute
  (1h, 6h), per hour (24h) or per day (7d).
* **Camera** limits the page to one camera.
* **Class checkboxes** hide or show classes. Unticking all but one gives a
  single-class view.

Every filter is stored in the URL, so you can bookmark or share a view. For
example, rabbits in the garden over the last week:

```
http://localhost:5173/overview?range=7d&camera=garden&cls=rabbit
```

![Filtered to garden rabbits](images/filtered-garden-rabbits.png)

**Pinned windows.** Add `until=` to freeze the window at a point in time, for
example to compare yesterday morning with today:

```
http://localhost:5173/overview?range=6h&until=2026-12-12T09:00:00Z
```

A pinned page doesn't auto-refresh and pauses the live feed. Click
**Show live** to go back to the rolling window. Without a pin, the page
refreshes every 15 seconds.

## 5. Reading the numbers correctly

* **Objects vs events.** One cat walking through a scene produces an *enter*
  and an *exit* event: 2 events, 1 object. The headline counts objects.
* **Chart buckets can add up to more than "Objects seen".** A rabbit that
  stays from 07:55 to 08:10 is counted in both the 07:00 and 08:00 buckets,
  because it really was there in both. The headline counts it once.
* **Tracking breaks inflate counts.** If an animal is hidden for longer than
  about a second (15 frames) and then reappears, it gets a new track and is
  counted again. Busy scenes with heavy occlusion over-count.
* **All times are UTC.**
* **Confidence** is the detector's score (0–1) for the best frame of each
  track. Low mean confidence for a class on one camera usually means the
  scene is hard (night, distance, odd angle). It's a hint to collect more
  training data from that camera.

## 6. Adding your own camera

The CPU edge node runs anywhere Docker or Python does:

```bash
# RTSP camera, counting line down the middle of the frame
docker compose --profile demo run --rm edge-cpu \
  --model=/models/eva-yolo11n-416.onnx \
  --source=rtsp://user:pass@192.168.1.50:554/stream1 \
  --camera-id=driveway \
  --amqp-url=amqp://guest:guest@rabbitmq:5672/%2F \
  --line=0.5,0,0.5,1 --stride=2
```

Or without Docker:

```bash
cd services/edge
pip install -r requirements.txt
python -m eva_edge.run --model ../../models/eva-yolo11n-416.onnx --source 0 --camera-id desk   # webcam, prints JSON
```

Useful options:

| Option | Meaning |
|---|---|
| `--source` | Video file, `rtsp://` URL, or a webcam index (`0`) |
| `--camera-id` | The name shown on the dashboard |
| `--line x1,y1,x2,y2` | Counting line as fractions of the frame. Emits `line_crossing` with `in` or `out` |
| `--conf 0.4` | Detection threshold. Raise it to cut false alarms, lower it to catch more |
| `--stride 2` | Run the model on every 2nd frame (halves CPU) |
| `--classes rabbit,cat` | Only report these classes |
| `--jsonl out.jsonl` | Write events to a file instead of RabbitMQ |

The GPU (DeepStream) node is configured from the **Devices** and **Cameras**
pages instead, but see the [known issues](known-issues.md): it doesn't publish
detections yet.

## 7. Alerts

Alert rules fire when enough matching events happen in a time window. Create
them on the **Alerts** page or through the API:

```bash
curl -X POST localhost:8080/api/alerts/ -H 'Content-Type: application/json' -d '{
  "name": "Rabbits in the veg patch",
  "event_type": "object_entered",
  "condition": {"class": "rabbit", "camera_id": "garden", "threshold_count": 2, "window_seconds": 600}
}'
```

The rule counts only events that match its class and camera. Triggers are
stored, visible under `/api/alerts/<id>/triggers/`, and pushed to `ws://…/ws/alerts/`.

## 8. Grafana

Grafana (http://localhost:3000) has provisioned dashboards on the same
database: System Overview, General Detection, Vehicles, People and Device
Health. They suit operations work (device health, raw event rates). The
Overview page in the console is the main place to look at detections.

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| Overview says "No detections in this window" | Is anything publishing? Run `docker compose logs edge-cpu django-worker`. Or seed demo data (section 2). Also try a wider range. |
| "Connecting to live updates…" never changes | The WebSocket can't reach `VITE_WS_URL` (default `ws://localhost:8080`). Check the `django` container is healthy. |
| "Couldn't load analytics" banner | The API is down or erroring. Run `docker compose logs django`. |
| Edge node logs `RabbitMQ not ready` | Normal for the first few seconds. It retries for about 5 minutes. |
| Counts look doubled | Check for two edge nodes using the same `--camera-id`. |
| `docker compose up` complains about GPUs | You've enabled `--profile gpu` or `--profile dev` on a machine without NVIDIA drivers. Leave those profiles off. |
