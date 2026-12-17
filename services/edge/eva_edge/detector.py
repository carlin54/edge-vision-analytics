"""ONNX YOLO (v8/11 export) inference with plain numpy pre/post-processing.

No torch or ultralytics at runtime: the image only needs onnxruntime, numpy
and OpenCV, which is what makes it viable on a small edge box.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np


@dataclass(frozen=True)
class Detection:
    cls: str
    score: float
    box: Tuple[float, float, float, float]  # x1, y1, x2, y2 in source pixels


def letterbox(img: np.ndarray, size: int) -> Tuple[np.ndarray, float, Tuple[int, int]]:
    """Resize keeping aspect ratio and pad to size x size with gray (114).

    Returns the padded image, the scale applied and the (pad_x, pad_y) offset,
    which ``scale_boxes`` uses to map boxes back to the source frame.
    """
    import cv2

    h, w = img.shape[:2]
    scale = min(size / h, size / w)
    nh, nw = int(round(h * scale)), int(round(w * scale))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    out = np.full((size, size, 3), 114, dtype=np.uint8)
    px, py = (size - nw) // 2, (size - nh) // 2
    out[py:py + nh, px:px + nw] = resized
    return out, scale, (px, py)


def iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """IoU between one box ``a`` [4] and many boxes ``b`` [N, 4] (x1y1x2y2)."""
    x1 = np.maximum(a[0], b[:, 0])
    y1 = np.maximum(a[1], b[:, 1])
    x2 = np.minimum(a[2], b[:, 2])
    y2 = np.minimum(a[3], b[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a + area_b - inter, 1e-9)


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thres: float) -> List[int]:
    order = scores.argsort()[::-1]
    keep: List[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        order = rest[iou(boxes[i], boxes[rest]) <= iou_thres]
    return keep


def decode(output: np.ndarray, names: Sequence[str], conf: float = 0.35, iou_thres: float = 0.5,
           allowed: Optional[Sequence[str]] = None) -> List[Tuple[int, float, np.ndarray]]:
    """Decode a YOLOv8/11 head output of shape [1, 4 + nc, N].

    Rows 0-3 are cx, cy, w, h in model-input pixels; the rest are per-class
    scores (no objectness). NMS is class-aware.
    """
    pred = output[0].T  # [N, 4 + nc]
    cls_scores = pred[:, 4:]
    cls_ids = cls_scores.argmax(axis=1)
    scores = cls_scores[np.arange(len(cls_ids)), cls_ids]
    mask = scores >= conf
    if allowed is not None:
        allowed_ids = {i for i, n in enumerate(names) if n in allowed}
        mask &= np.isin(cls_ids, list(allowed_ids))
    pred, cls_ids, scores = pred[mask], cls_ids[mask], scores[mask]
    if not len(pred):
        return []
    xyxy = np.empty((len(pred), 4), dtype=np.float32)
    xyxy[:, 0] = pred[:, 0] - pred[:, 2] / 2
    xyxy[:, 1] = pred[:, 1] - pred[:, 3] / 2
    xyxy[:, 2] = pred[:, 0] + pred[:, 2] / 2
    xyxy[:, 3] = pred[:, 1] + pred[:, 3] / 2
    out = []
    for c in np.unique(cls_ids):
        idx = np.where(cls_ids == c)[0]
        for k in nms(xyxy[idx], scores[idx], iou_thres):
            j = idx[k]
            out.append((int(c), float(scores[j]), xyxy[j]))
    out.sort(key=lambda d: -d[1])
    return out


def scale_boxes(box: np.ndarray, scale: float, pad: Tuple[int, int], shape: Tuple[int, int]) -> Tuple[float, ...]:
    h, w = shape
    x1 = (box[0] - pad[0]) / scale
    y1 = (box[1] - pad[1]) / scale
    x2 = (box[2] - pad[0]) / scale
    y2 = (box[3] - pad[1]) / scale
    return (float(np.clip(x1, 0, w)), float(np.clip(y1, 0, h)), float(np.clip(x2, 0, w)), float(np.clip(y2, 0, h)))


def names_from_metadata(meta: dict) -> Optional[List[str]]:
    """Ultralytics ONNX exports embed ``names`` as a Python dict literal."""
    raw = meta.get("names")
    if not raw:
        return None
    parsed = ast.literal_eval(raw)
    return [parsed[i] for i in sorted(parsed)]


class OnnxDetector:
    def __init__(self, model_path: str, names: Optional[Sequence[str]] = None, conf: float = 0.35,
                 iou_thres: float = 0.5, allowed: Optional[Sequence[str]] = None, threads: int = 0):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(model_path, opts, providers=ort.get_available_providers())
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        self.size = int(inp.shape[2]) if isinstance(inp.shape[2], int) else 640
        meta = self.session.get_modelmeta().custom_metadata_map
        self.names = list(names or names_from_metadata(meta) or [])
        if not self.names:
            raise ValueError("Class names not found in model metadata; pass --names")
        self.conf, self.iou_thres, self.allowed = conf, iou_thres, allowed

    def __call__(self, frame_bgr: np.ndarray) -> List[Detection]:
        img, scale, pad = letterbox(frame_bgr, self.size)
        x = img[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        out = self.session.run(None, {self.input_name: np.ascontiguousarray(x)})[0]
        dets = decode(out, self.names, self.conf, self.iou_thres, self.allowed)
        shape = frame_bgr.shape[:2]
        return [Detection(self.names[c], s, scale_boxes(b, scale, pad, shape)) for c, s, b in dets]
