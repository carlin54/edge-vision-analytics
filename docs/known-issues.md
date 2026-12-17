# Known issues and audit notes

This is an honest list. The first section covers what was broken in the
original commit and is now fixed. The second covers what is still wrong or
unfinished.

## Fixed in this release

| Problem | Impact | Fix |
|---|---|---|
| `events/admin.py` imported a `TritonServer` model that doesn't exist, and listed fields that don't exist | **The Django backend crashed on startup.** No API, no workers. | Admin rewritten against the real models |
| `0001_initial` migration didn't match `models.py` (index names, id types) | `makemigrations --check` failed, so schema drift was invisible | Added `0002_sync_models_with_initial`. CI now runs `makemigrations --check` |
| No migration step in the default compose profile (only `--profile dev` migrated) | `docker compose up` served 500s | One-shot `migrate` service that the API and workers wait on |
| Triton (GPU reservation) was in the default profile | `docker compose up` failed on any machine without an NVIDIA GPU | Triton moved to the `gpu`, `dev` and `prod` profiles |
| Grafana dashboards queried `events_event.class`; the column is `cls` | Every per-class Grafana panel errored | SQL fixed in all four dashboards |
| Alert rules with a class filter counted events of **every** class toward the threshold, and the camera clause was a no-op ternary | "3 dogs in 60 s" fired on 2 cats and a dog | `alert_window_count`, with regression tests at the unit and SIT levels |
| Frontend had no `vite-env.d.ts` | `npm run build` (`tsc`) failed, so no production build was possible | Added |
| `useWebSocket` reconnected after unmount, and reopened on every render when given an inline callback | Leaked sockets and reconnect storms when moving between pages | Rewritten with a disposal flag and a callback ref |
| The `init-dev-data` service only ran `migrate`, never `init_dev_data` | Dev seed data was never created | Runs both |
| The env block was copied six times in `docker-compose.yaml` | Config drift waiting to happen | YAML anchors |
| The Alerts form only offered zone and dwell event types, which no edge node sends | No alert created in the console could ever fire | The form offers *Object entered*, *Object exited* and *Line crossing*, plus a class list. Covered by an e2e test |
| The Alerts page read `results` from the trigger-history endpoint, which returns a plain list | Trigger history always said "No triggers yet" | Reads the list. Covered by an e2e test |
| The edge node exited when a camera stream dropped | One network blip stopped a camera until someone restarted it | Reconnects every 2 s |
| No tests or CI of any kind | — | Unit tests (Django, edge, training), five SIT tiers, GitHub Actions |

## Still open

### The DeepStream node publishes no detection events

`services/deepstream/src/main.cpp` installs a pad probe whose body is a comment
describing what it *would* do (iterate `NvDsBatchMeta`, read analytics meta,
publish). It returns without doing anything. `capture.cpp` has a matching
`TODO: publish metadata`. The GPU pipeline runs, but nothing it sees reaches
the backend.

I did not attempt this. It can't be compiled or tested without the DeepStream
SDK and an NVIDIA GPU, and unverified C++ is worse than an honest stub. The
CPU edge node (`services/edge`) publishes the exact schema the backend
expects, so the rest of the system is exercised end to end. Implementing the
probe means mapping `NvDsObjectMeta` to the same JSON that
`services/edge/eva_edge/events.py` builds.

### Security (fine for a demo, not for deployment)

* **The API has no authentication.** DRF is set to `AllowAny` with no
  authentication classes. Anyone who can reach port 8080 can read events,
  change camera configs and start training jobs.
* `DJANGO_DEBUG` defaults to `1` and `ALLOWED_HOSTS` defaults to `*`.
* Grafana allows anonymous **viewing** (it used to default to anonymous Admin). Its admin password defaults to `admin`; set `GF_SECURITY_ADMIN_PASSWORD`.
* Camera passwords are stored in plain text. The snapshot endpoint puts them
  in the RTSP URL it passes to `ffmpeg`, so they show up in process listings.
* `training-scheduler` mounts `/var/run/docker.sock`, which is root on the
  host.
* RabbitMQ uses `guest/guest`.

### Analytics

* Hour-of-day and bucket labels are UTC only. There is no per-site time zone.
* The summary endpoint does N+1 aggregates (per class and per camera); see the
  scaling notes in [architecture](architecture.md).
* Alert rules have no cool-down. Once a rule's threshold is reached, every
  further matching event in the window fires it again.
* Demo data (`seed_demo_events`) is synthetic. It is labelled as such in the
  docs and is only for demos and tests.

### Model

* Trained on about 3k images (CPU run) or about 8k (GPU run) from Open Images.
  That is enough for a credible demo, not a product. Open Images boxes are
  noisy, and rabbits are rare in the official validation split (63 images),
  so rabbit validation numbers have wide error bars. Use the **test** split
  numbers.
* Open Images is mostly well-composed photos. Night-time IR, high-angle CCTV
  and partial occlusion are under-represented, so expect a domain gap on real
  security cameras. The training docs describe how to close it with captured
  frames.

### UI

* The legacy pages (Cameras, Devices, Training and so on) have navigation and
  axe coverage but no behavioural e2e tests. Alerts is the exception: it was
  fixed and is now covered.
* No dark mode.
