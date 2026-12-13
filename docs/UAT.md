# Edge Vision Analytics user acceptance test

Run this on a clean machine with Docker, starting from a fresh clone. Each step says what to do
and what should happen. Mark each step **Pass** or **Fail**, and add a note for any failure.

You need:
- Docker with Compose v2, and about 6 GB of free disk space.
- Python 3.10 or newer with `pip install pika`, for the example scripts.
- For section F, an internet connection and about 3 GB more disk space. Section F takes about 2.5 hours on a CPU; skip it unless the model changed.

## A. Install

| # | Do | Expect | Result |
|---|---|---|---|
| A1 | `docker compose --profile demo up -d --build` | It finishes without errors. `docker compose --profile demo ps` shows every service running or healthy, and `migrate` exited with code 0 | |
| A2 | Open http://localhost:5173 | The console opens on **Overview**, with *Edge Vision* and the page list on the left. No error banner | |
| A3 | Wait 60 seconds | *Live updates on.* shows. **Live detections** lists a rabbit, a car, a cat and a dog from camera `garden` | |
| A4 | `curl -s "localhost:8080/api/events/summary/?range=1h"` | JSON with `totals.objects` above 0 | |

## B. Dashboard

| # | Do | Expect | Result |
|---|---|---|---|
| B1 | `docker compose run --rm django python manage.py seed_demo_events --hours 168`, then reload the page and click **7d** | *Objects seen* is in the thousands. *Objects over time* has four named lines. Four cameras appear under **By camera** | |
| B2 | Untick **car**, **cat** and **dog** | Only the blue rabbit line stays. The rabbit is still blue. The address bar includes `cls=rabbit` | |
| B3 | Choose camera **garden** | Every number and chart changes to garden only. The address bar includes `camera=garden` | |
| B4 | Copy the address, open it in a private window | The same view opens, with the same numbers | |
| B5 | Click **24h**, then hover over the chart | A tooltip lists every visible class at that hour | |
| B6 | Press Tab until the chart is focused, then press → a few times | The tooltip moves one bucket at a time | |
| B7 | Click **Show table** | The chart is replaced by a table of the same numbers. **Show chart** swaps back | |
| B8 | Click a camera's name in **By camera** | The page filters to that camera | |
| B9 | Add `&until=2026-12-12T09:00:00Z` to the address | The page says it shows data up to that time and offers **Show live**, which returns to the rolling window | |
| B10 | Make the browser window as narrow as it goes (about 320 px) | The page list becomes a bar across the top. Nothing is cut off; only the camera table may scroll sideways | |

## C. Edge node

| # | Do | Expect | Result |
|---|---|---|---|
| C1 | `docker run --rm -v "$PWD/models:/models:ro" -v "$PWD/media:/media:ro" -v "$PWD:/out" edge-vision-analytics-edge-cpu --model /models/eva-yolo11n-416.onnx --source /media/demo.mp4 --camera-id garden --jsonl /out/events.jsonl` | It ends with `Published 24 events` within about a minute | |
| C2 | `python training/eval_demo_clip.py events.jsonl` | `"shots": 12, "detected": 12, "false_objects": 0` | |
| C3 | Repeat C1 with `--line 0.5,0,0.5,1 --classes cat` | Only cat events are written | |
| C4 | `python examples/events/publish_event.py --camera uat --cls dog` | The event prints, and appears in the console's **Live detections** within a second | |
| C5 | If you have a camera: `EDGE_SOURCE=<its rtsp:// address> EDGE_CAMERA_ID=uat-cam docker compose --profile demo up -d edge-cpu`, then walk past it with a dog or cat, or hold up a photo of one | A detection from `uat-cam` appears in **Live detections** | |
| C6 | While C5 runs, unplug the camera's network for 10 seconds, then plug it back | `docker compose logs edge-cpu` shows *reconnecting*, then detections resume without restarting the container | |

## D. Alerts

| # | Do | Expect | Result |
|---|---|---|---|
| D1 | Open **Alerts**, click **New alert rule**, then **Create rule** without a name | *Give the rule a name.* appears and nothing is saved | |
| D2 | Create: name `UAT rabbits`, When *Object entered*, Class *rabbit*, Camera `uat`, at least 2 within 600 seconds | The rule appears with `class: rabbit` and `camera: uat` | |
| D3 | Run `python examples/events/publish_event.py --camera uat --cls cat` | Nothing fires (a cat doesn't match) | |
| D4 | Run `python examples/events/publish_event.py --camera uat --cls rabbit` twice | After the second, **Live alerts** shows *UAT rabbits: 2 object entered events* | |
| D5 | Click the rule | **Trigger history** shows one trigger, *count: 2 in 600s* | |
| D6 | Click **Disable**, then repeat D4 | The dot turns grey and nothing fires | |
| D7 | Click **Delete** | The rule disappears | |

## E. Grafana

| # | Do | Expect | Result |
|---|---|---|---|
| E1 | Open http://localhost:3000 and the *General Detection* dashboard | Its per-class panels show data, with no *query error* | |

## F. Training (only when the model or training code changed)

| # | Do | Expect | Result |
|---|---|---|---|
| F1 | In `training/`: make a virtual environment, `pip install -r requirements.txt`, `make test` | 11 tests pass | |
| F2 | `make data` | Finishes in a few minutes. `data/oi4/dataset_card.json` lists about 800 train images per class, and 512 val and 594 test images in all | |
| F3 | `make train` | Ends with `runs/oi4-yolo11n-416/report.json` and `weights/best.onnx`. Test mAP@50 is within 0.02 of the README's 0.888 | |
| F4 | Run C1 and C2 with the new `best.onnx` | At least 11 of 12 shots detected | |

## G. Shut down

| # | Do | Expect | Result |
|---|---|---|---|
| G1 | `docker compose --profile demo down` | All containers stop | |
| G2 | `docker compose --profile demo up -d`, then open the console | The data from section B is still there | |
| G3 | `docker compose --profile demo down -v` | The containers and the database are removed | |

## Sign-off

| Tester | Date | OS and Docker version | Browser | Commit | Overall |
|---|---|---|---|---|---|
| | | | | | |
