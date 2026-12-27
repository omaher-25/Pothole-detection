"""Detector backends for lightweight CPU pothole inference."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from pothole_detector.config import DetectorConfig
from pothole_detector.model.postprocess import (
    SeverityLevel,
    decode_yolo_onnx,
    estimate_severity,
    nms_boxes,
    preprocess_letterbox,
)


@dataclass(slots=True)
class Detection:
    """Single detected pothole in pixel coordinates of the source frame."""

    x1: int
    y1: int
    x2: int
    y2: int
    confidence: float
    area_ratio: float
    severity: SeverityLevel
    label: str = "pothole"


class BaseDetector(ABC):
    """Abstract detector interface."""

    @abstractmethod
    def detect(self, frame_bgr: np.ndarray) -> list[Detection]:
        """Run inference on an HxWx3 BGR frame and return filtered detections."""


def _build_detections(
    raw_boxes: list[tuple[int, int, int, int, float]],
    frame_shape: tuple[int, ...],
) -> list[Detection]:
    frame_h, frame_w = frame_shape[:2]
    frame_area = float(max(1, frame_h * frame_w))
    detections: list[Detection] = []
    for x1, y1, x2, y2, conf in raw_boxes:
        area_ratio = (max(0, x2 - x1) * max(0, y2 - y1)) / frame_area
        detections.append(
            Detection(
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                confidence=round(conf, 4),
                area_ratio=round(area_ratio, 5),
                severity=estimate_severity(area_ratio, conf),
            )
        )
    return detections


class _BaseONNXDetector(BaseDetector):
    """Shared ONNX Runtime session setup for CPU-optimized inference."""

    def __init__(self, cfg: DetectorConfig) -> None:
        try:
            import onnxruntime as ort  # type: ignore
        except ImportError as exc:
            raise ImportError(
                "onnxruntime is required for ONNX inference. Install with: pip install onnxruntime"
            ) from exc

        model_path = Path(cfg.model_path)
        if not model_path.exists():
            raise FileNotFoundError(
                f"ONNX model not found at {model_path}. Train/export a model using "
                "scripts/train_yolo.py or scripts/train_tiny_net.py, or run with --backend heuristic."
            )

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, cfg.num_threads)
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self.cfg = cfg
        self.session = ort.InferenceSession(
            str(model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name


class ONNXYOLODetector(_BaseONNXDetector):
    """Runs exported YOLOv8n / YOLO11n ONNX model on CPU."""

    def detect(self, frame_bgr: np.ndarray) -> list[Detection]:
        lb = preprocess_letterbox(frame_bgr, input_size=self.cfg.input_size)
        outputs = self.session.run(None, {self.input_name: lb.tensor})
        raw_boxes = decode_yolo_onnx(
            outputs[0],
            lb=lb,
            conf_threshold=self.cfg.conf_threshold,
            iou_threshold=self.cfg.iou_threshold,
            min_area_ratio=self.cfg.min_box_area_ratio,
            max_area_ratio=self.cfg.max_box_area_ratio,
        )
        return _build_detections(raw_boxes, frame_bgr.shape)


class OpenCVHeuristicDetector(BaseDetector):
    """Zero-weights road-depression heuristic detector for instant pipeline testing.

    Inspects the lower road region (bottom 65% of frame) for dark, rough, enclosed
    depressions relative to local pavement brightness. Intended for hardware/stream
    testing before a trained ONNX model is dropped in.
    """

    def __init__(self, cfg: DetectorConfig) -> None:
        self.cfg = cfg

    def detect(self, frame_bgr: np.ndarray) -> list[Detection]:
        try:
            import cv2  # type: ignore
        except ImportError:
            return self._detect_numpy_only(frame_bgr)

        h, w = frame_bgr.shape[:2]
        roi_top = int(h * 0.35)
        roi = frame_bgr[roi_top:, :]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (9, 9), 0)

        # Highlight dark depressions relative to local pavement background
        local_bg = cv2.GaussianBlur(blurred, (51, 51), 0)
        diff = cv2.subtract(local_bg, blurred)
        _, mask = cv2.threshold(diff, 26, 255, cv2.THRESH_BINARY)

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_area = float(max(1, h * w))

        candidates: list[tuple[int, int, int, int]] = []
        scores: list[float] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            box_area = float(bw * bh)
            area_ratio = box_area / frame_area
            if not (self.cfg.min_box_area_ratio <= area_ratio <= self.cfg.max_box_area_ratio):
                continue
            aspect = bw / max(1.0, float(bh))
            if aspect < 0.35 or aspect > 4.5:
                continue

            patch_diff = float(np.mean(diff[y : y + bh, x : x + bw]))
            conf = min(0.95, max(0.30, patch_diff / 60.0))
            if conf >= self.cfg.conf_threshold:
                candidates.append((x, y + roi_top, x + bw, y + roi_top + bh))
                scores.append(conf)

        if not candidates:
            return []

        boxes_arr = np.array(candidates, dtype=np.float32)
        scores_arr = np.array(scores, dtype=np.float32)
        keep = nms_boxes(boxes_arr, scores_arr, self.cfg.iou_threshold)
        raw = [(*candidates[i], float(scores[i])) for i in keep]
        return _build_detections(raw, frame_bgr.shape)

    def _detect_numpy_only(self, frame_bgr: np.ndarray) -> list[Detection]:
        """Pure-NumPy dark-patch detector fallback when cv2 is absent."""
        h, w = frame_bgr.shape[:2]
        roi_top = int(h * 0.35)
        roi = frame_bgr[roi_top:, :].astype(np.float32)
        gray = 0.114 * roi[:, :, 0] + 0.587 * roi[:, :, 1] + 0.299 * roi[:, :, 2]
        road_median = float(np.median(gray))
        dark_mask = (road_median - gray) > 45.0
        if not np.any(dark_mask):
            return []

        ys, xs = np.where(dark_mask)
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        y1, y2 = int(ys.min()) + roi_top, int(ys.max()) + 1 + roi_top
        area_ratio = ((x2 - x1) * (y2 - y1)) / float(max(1, h * w))
        if not (self.cfg.min_box_area_ratio <= area_ratio <= self.cfg.max_box_area_ratio):
            return []
        conf = min(0.85, float(dark_mask.mean()) * 4.0 + 0.35)
        if conf < self.cfg.conf_threshold:
            return []
        return _build_detections([(x1, y1, x2, y2, conf)], frame_bgr.shape)


def create_detector(cfg: DetectorConfig) -> BaseDetector:
    """Instantiate the configured lightweight pothole detector."""
    if cfg.backend == "onnx_yolo":
        return ONNXYOLODetector(cfg)
    if cfg.backend == "heuristic":
        return OpenCVHeuristicDetector(cfg)
    raise ValueError(f"Unknown detector backend: {cfg.backend}")
