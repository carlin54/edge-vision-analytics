#!/usr/bin/env python3
"""Run the detector on a video file, RTSP stream or webcam and publish events.

Examples:
    # Video file, events printed as JSON lines
    python -m eva_edge.run --model models/eva-yolo11n-416.onnx --source clip.mp4 --camera-id garden

    # RTSP camera into the full stack
    python -m eva_edge.run --model ... --source rtsp://cam/stream --camera-id driveway \
        --amqp-url amqp://guest:guest@localhost:5672/%2F --line 0.5,0,0.5,1
"""
from __future__ import annotations

import argparse
import logging
import signal
import time

from .detector import OnnxDetector
from .events import to_payload
from .publishers import AmqpPublisher, JsonlPublisher, StdoutPublisher
from .tracker import IouTracker, TrackerConfig

log = logging.getLogger("eva_edge")


def parse_line(spec: str):
    """'x1,y1,x2,y2' in 0..1 frame fractions."""
    vals = [float(v) for v in spec.split(",")]
    if len(vals) != 4 or not all(0 <= v <= 1 for v in vals):
        raise argparse.ArgumentTypeError("--line needs four numbers in 0..1: x1,y1,x2,y2")
    return (vals[0], vals[1]), (vals[2], vals[3])


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True, help="ONNX exported by training/train.py")
    p.add_argument("--source", required=True, help="Video path, rtsp:// URL, or webcam index (0)")
    p.add_argument("--camera-id", required=True)
    p.add_argument("--device-id", default="edge-cpu-1")
    p.add_argument("--conf", type=float, default=0.4)
    p.add_argument("--classes", default="rabbit,car,cat,dog", help="Comma list of classes to report")
    p.add_argument("--names", help="Comma list of class names if the ONNX has no metadata")
    p.add_argument("--line", type=parse_line, help="Counting line x1,y1,x2,y2 as frame fractions")
    p.add_argument("--stride", type=int, default=1, help="Run the model on every Nth frame")
    p.add_argument("--realtime", action="store_true", help="Throttle file playback to its native FPS")
    p.add_argument("--loop", action="store_true", help="Loop a video file forever (demo mode)")
    p.add_argument("--amqp-url", help="Publish to RabbitMQ; otherwise print JSON lines")
    p.add_argument("--jsonl", help="Append events to this file instead")
    p.add_argument("--threads", type=int, default=0)
    return p


RECONNECT_S = 2.0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    import cv2

    detector = OnnxDetector(args.model, names=args.names.split(",") if args.names else None, conf=args.conf,
                            allowed=args.classes.split(",") if args.classes else None, threads=args.threads)
    publisher = (AmqpPublisher(args.amqp_url) if args.amqp_url
                 else JsonlPublisher(args.jsonl) if args.jsonl else StdoutPublisher())
    model_name = args.model.replace("\\", "/").rsplit("/", 1)[-1]
    # Tracker ids are prefixed with a per-process run id so a restarted node
    # never reuses an id (which the dashboard would merge into one object).
    run_id = format(int(time.time()) % 1_000_000, "x")

    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    source = int(args.source) if args.source.isdigit() else args.source
    is_file = isinstance(source, str) and not source.startswith(("rtsp://", "http://", "https://"))
    n_events = 0
    n_opens = 0
    next_track_id = 1  # carried across file loops so each pass counts as new objects
    while not stop:
        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            if n_opens == 0:
                log.error("Cannot open source %s", args.source)
                return 2
            log.warning("Cannot reopen %s; retrying in %.0f s", args.source, RECONNECT_S)
            time.sleep(RECONNECT_S)
            continue
        n_opens += 1
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        line = None
        tracker = None
        shape = (1, 1)
        t_start, frame_i = time.time(), 0
        log.info("Opened %s at %.1f fps", args.source, fps)
        while not stop:
            ok, frame = cap.read()
            if not ok:
                break
            frame_i += 1
            h, w = shape = frame.shape[:2]
            if tracker is None:
                if args.line:
                    (ax, ay), (bx, by) = args.line
                    line = ((ax * w, ay * h), (bx * w, by * h))
                # Tracker thresholds are in model-frames, so scale by stride.
                tracker = IouTracker(TrackerConfig(line=line, max_missed=max(3, 15 // args.stride),
                                                   min_hits=3 if args.stride == 1 else 2), next_id=next_track_id)
            if frame_i % args.stride:
                continue
            ts = t_start + frame_i / fps if is_file else time.time()
            for etype, track, extra in tracker.update(detector(frame), ts):
                payload = to_payload(etype, track, extra, camera_id=args.camera_id, device_id=args.device_id,
                                     frame_shape=(h, w), model=model_name, run_id=run_id)
                if is_file:  # position in the video, for offline evaluation
                    t_evt = track.first_ts if etype == "object_entered" else track.last_ts
                    payload["attrs"]["stream_s"] = round(t_evt - t_start, 2)
                publisher.publish(payload)
                n_events += 1
            if args.realtime and is_file:
                lag = (t_start + frame_i / fps) - time.time()
                if lag > 0:
                    time.sleep(lag)
        if tracker:
            for etype, track, extra in tracker.flush():
                publisher.publish(to_payload(etype, track, extra, camera_id=args.camera_id,
                                             device_id=args.device_id, frame_shape=shape, model=model_name,
                                             run_id=run_id))
                n_events += 1
        cap.release()
        if tracker:
            next_track_id = tracker.next_id
        if stop or (is_file and not args.loop):
            break
        if not is_file:  # a camera or stream dropped: reconnect rather than exit
            log.warning("Stream %s ended; reconnecting in %.0f s", args.source, RECONNECT_S)
            time.sleep(RECONNECT_S)
    publisher.close()
    log.info("Published %d events", n_events)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
