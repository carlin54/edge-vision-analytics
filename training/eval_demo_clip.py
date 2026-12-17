#!/usr/bin/env python3
"""End-to-end check: did the edge node report the right animal for each shot?

Runs on the JSONL the edge node writes (``--jsonl``) for ``media/demo.mp4``
and compares, shot by shot, against ``media/demo_shots.json``. This measures
the whole edge path (decode, detector, tracker, event builder), not just
mAP. It's a smoke test on 12 shots, not a benchmark.

    python -m eva_edge.run --model ../models/eva-yolo11n-416.onnx --source ../media/demo.mp4 \
        --camera-id demo --jsonl /tmp/demo.jsonl          # from services/edge
    python eval_demo_clip.py /tmp/demo.jsonl
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("events", type=Path)
    p.add_argument("--shots", type=Path, default=Path(__file__).parent.parent / "media" / "demo_shots.json")
    p.add_argument("--seconds", type=float, default=3.0)
    p.add_argument("--gap", type=float, default=1.0)
    args = p.parse_args(argv)

    shots = json.loads(args.shots.read_text())
    events = [json.loads(line) for line in args.events.read_text().splitlines() if line.strip()]
    entered = [e for e in events if e["event_type"] == "object_entered"]
    if not entered:
        raise SystemExit("no object_entered events")
    period = args.seconds + args.gap

    per_shot = [Counter() for _ in shots]
    for e in entered:
        k = int(e["attrs"]["stream_s"] // period)
        if 0 <= k < len(shots):
            per_shot[k][e["class"]] += 1

    correct = 0
    rows = []
    for shot, counts in zip(shots, per_shot):
        hit = shot["class"] in counts
        extra = sum(n for c, n in counts.items() if c != shot["class"])
        correct += hit
        rows.append({"truth": shot["class"], "reported": dict(counts), "hit": hit, "false_objects": extra})
    result = {"shots": len(shots), "detected": correct, "false_objects": sum(r["false_objects"] for r in rows),
              "rows": rows}
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
