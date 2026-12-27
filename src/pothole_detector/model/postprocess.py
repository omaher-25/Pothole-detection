"""Pure-NumPy preprocessing, NMS, grid decoding, and severity scoring."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

SeverityLevel = Literal["LOW", "MEDIUM", "HIGH"]


@dataclass(slots=True)
class LetterboxResult:
    """Metadata needed to map padded model coordinates back to original frame."""

    tensor: np.ndarray  # Shape: (1, 3, target_size, target_size), float32 in [0, 1]
    scale: float
    pad_x: int
    pad_y: int
    orig_width: int
    orig_height: int


def _resize_rgb(image: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Resize HxWx3 uint8 array using cv2 when installed, or fast NumPy fallback."""
    try:
        import cv2  # type: ignore

        return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    except ImportError:
        # Nearest-neighbor/bilinear lightweight fallback so tests & headless runs need no cv2.
        y_idx = np.clip((np.arange(new_h) * image.shape[0] / new_h).astype(np.int32), 0, image.shape[0] - 1)
        x_idx = np.clip((np.arange(new_w) * image.shape[1] / new_w).astype(np.int32), 0, image.shape[1] - 1)
        return image[y_idx][:, x_idx]


def preprocess_letterbox(
    frame_bgr: np.ndarray,
    input_size: int = 416,
    bgr_to_rgb: bool = True,
) -> LetterboxResult:
    """Letterbox-resize an HxWx3 image to NCHW float32 tensor in [0, 1]."""
    if frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 image, got shape {frame_bgr.shape}")

    orig_h, orig_w = frame_bgr.shape[:2]
    scale = min(input_size / orig_w, input_size / orig_h)
    new_w = max(1, int(round(orig_w * scale)))
    new_h = max(1, int(round(orig_h * scale)))

    resized = _resize_rgb(frame_bgr, new_w, new_h)
    if bgr_to_rgb:
        resized = resized[:, :, ::-1]

    canvas = np.full((input_size, input_size, 3), 114, dtype=np.uint8)
    pad_x = (input_size - new_w) // 2
    pad_y = (input_size - new_h) // 2
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized

    tensor = np.ascontiguousarray(canvas.transpose(2, 0, 1), dtype=np.float32) / 255.0
    return LetterboxResult(
        tensor=tensor[None, ...],
        scale=scale,
        pad_x=pad_x,
        pad_y=pad_y,
        orig_width=orig_w,
        orig_height=orig_h,
    )


def nms_boxes(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    """Perform pure-NumPy Non-Maximum Suppression on [N, 4] xyxy boxes."""
    if len(boxes) == 0:
        return []

    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]

    keep: list[int] = []
    while order.size > 0:
        idx = int(order[0])
        keep.append(idx)
        if order.size == 1:
            break

        rest = order[1:]
        xx1 = np.maximum(x1[idx], x1[rest])
        yy1 = np.maximum(y1[idx], y1[rest])
        xx2 = np.minimum(x2[idx], x2[rest])
        yy2 = np.minimum(y2[idx], y2[rest])

        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[idx] + areas[rest] - inter + 1e-6
        iou = inter / union
        order = rest[iou <= iou_threshold]

    return keep


def unletterbox_boxes(boxes_xyxy: np.ndarray, lb: LetterboxResult) -> np.ndarray:
    """Map boxes from letterboxed input_size coordinates back to original frame."""
    if len(boxes_xyxy) == 0:
        return boxes_xyxy.reshape(0, 4)

    out = boxes_xyxy.astype(np.float32).copy()
    out[:, [0, 2]] = (out[:, [0, 2]] - lb.pad_x) / lb.scale
    out[:, [1, 3]] = (out[:, [1, 3]] - lb.pad_y) / lb.scale
    out[:, [0, 2]] = np.clip(out[:, [0, 2]], 0.0, float(lb.orig_width))
    out[:, [1, 3]] = np.clip(out[:, [1, 3]], 0.0, float(lb.orig_height))
    return out


def decode_yolo_onnx(
    output: np.ndarray,
    lb: LetterboxResult,
    conf_threshold: float,
    iou_threshold: float,
    min_area_ratio: float = 0.002,
    max_area_ratio: float = 0.65,
) -> list[tuple[int, int, int, int, float]]:
    """Decode Ultralytics YOLOv8/YOLO11 ONNX output into (x1, y1, x2, y2, conf) tuples.

    Supports both:
    - Raw export: (1, 4 + num_classes, num_anchors) e.g. (1, 5, 3549)
    - Transposed export: (1, num_anchors, 4 + num_classes)
    """
    preds = np.squeeze(output, axis=0)
    if preds.ndim != 2:
        raise ValueError(f"Expected 2D squeezed YOLO output, got {output.shape}")

    # Normalize to shape (num_anchors, 4 + num_classes)
    if (preds.shape[0] < preds.shape[1] and preds.shape[0] <= 128) or (
        preds.shape[1] < 5 <= preds.shape[0]
    ):
        preds = preds.T

    if preds.shape[1] < 5:
        raise ValueError(f"Unexpected YOLO channel count: {preds.shape}")

    xywh = preds[:, :4]
    class_scores = preds[:, 4:]
    scores = class_scores.max(axis=1)

    mask = scores >= conf_threshold
    if not np.any(mask):
        return []

    xywh = xywh[mask]
    scores = scores[mask]

    # Convert center-xywh to xyxy in letterboxed coordinates
    cx, cy, w, h = xywh[:, 0], xywh[:, 1], xywh[:, 2], xywh[:, 3]
    boxes_lb = np.stack([cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0], axis=1)
    boxes = unletterbox_boxes(boxes_lb, lb)

    keep = nms_boxes(boxes, scores, iou_threshold)
    frame_area = float(max(1, lb.orig_width * lb.orig_height))

    results: list[tuple[int, int, int, int, float]] = []
    for idx in keep:
        x1, y1, x2, y2 = boxes[idx]
        box_area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        area_ratio = box_area / frame_area
        if min_area_ratio <= area_ratio <= max_area_ratio:
            results.append((int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2)), float(scores[idx])))
    return results


def estimate_severity(area_ratio: float, confidence: float) -> SeverityLevel:
    """Estimate pothole severity from normalized box area and confidence."""
    weighted = area_ratio * (0.7 + 0.3 * confidence)
    if weighted >= 0.045:
        return "HIGH"
    if weighted >= 0.015:
        return "MEDIUM"
    return "LOW"
