# DeepStream edge node (C++)

This container pulls its runtime config from RabbitMQ, builds a multi-source DeepStream pipeline, runs inference via Triton, and publishes analytics events back to RabbitMQ.

## What it does
- Subscribe to a `config` queue, load JSON config (see `config/config.example.json`).
- Build pipeline: `nvurisrcbin` (per RTSP) → `nvstreammux` → `nvinferserver` (Triton YOLO) → optional `nvtracker` → C++ pad probes for analytics (counts, zones, dwell) → `nvmsgconv`/`nvmsgbroker` (AMQP) to an `events` queue.
- On newer config version, reload sources/zones/thresholds; restart pipeline if the model changes.
- Publish compact JSON events with `config_version`, `camera_id`, `event_type`, `class`, `tracker_id`, `bbox/zone`, `score`, `ts`.

## Base configs to start from (NVIDIA samples)
- DeepStream pipeline: `deepstream/samples/configs/deepstream-app/source30_1080p_dec_infer-resnet_tiled_display_int8.txt` (multi-source layout).
- Triton infer plugin: `deepstream/samples/configs/deepstream-app-triton/config_infer_server_primary.txt`.
- YOLO primary infer configs (DS 8): see NVIDIA’s YOLO sample configs under `deepstream/samples/configs/deepstream-app-triton/` (e.g., `config_infer_server_primary_yoloV8.txt`) for tensor/meta parsing.
- Message converter/broker: `deepstream/samples/configs/deepstream-app/source30_.../dstest5_msgconv_broker_config.txt` shows how to wire `nvmsgconv`/`nvmsgbroker`.

## Config JSON (control plane)
- Sent by Django (or another service) to RabbitMQ `config` queue.
- DeepStream consumes the latest message at boot and watches for updates.
- Full snapshot with `version` to keep idempotent.
- Example: `config/config.example.json`.

## Event schema (data plane)
- Published to RabbitMQ `events` queue as JSON.
- Suggested fields:
  - `config_version`, `camera_id`, `ts`
  - `event_type` (e.g., `zone_enter`, `zone_exit`, `line_cross`, `dwell_alert`)
  - `class`, `tracker_id`, `score`
  - `bbox` (`x`, `y`, `w`, `h` in normalized or pixel coordinates)
  - `zone_id` / `line_id`, `dwell_s` (when applicable)

## Building blocks in C++
- Use `nvinferserver` to hit Triton with your YOLO model.
- Use `nvmsgconv` + `nvmsgbroker` (AMQP plugin) to avoid custom AMQP code.
- Add pad probes on `nvosd` sink or post-tracker to compute analytics:
  - per-class counts
  - line/zone enter/exit
  - dwell/loiter (track duration in polygon)
  - crowding thresholds
- Emit both per-event and small rollups (e.g., counts per 10s) to keep volumes low.

## Run (dev)
- Mount configs and model repo:
  - `/workspace/deepstream/config` → contains the JSON config and DS txt configs.
  - Point `nvinferserver` to Triton at `TRITON_GRPC_URL` from env or config.
- Startup flow:
  1) Fetch config from RabbitMQ; if missing, exit with a clear log.
  2) Build pipeline from config.
  3) Subscribe to config updates; apply safe-in-place changes, restart on model change.

## TODO (implementation stubs)
- C++ app that:
  - connects to RabbitMQ, pulls config JSON
  - builds the pipeline from the JSON (sources, zones, thresholds, model name)
  - installs probes, wires `nvmsgconv`/`nvmsgbroker`
  - handles config versioning and reloads
- Bring over the NVIDIA sample configs listed above and adapt paths to this repo layout.

