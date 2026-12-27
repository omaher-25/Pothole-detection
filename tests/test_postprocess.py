"""Tests for preprocessing, YOLO decoding, NMS, and severity estimation."""

import numpy as np

from pothole_detector.model.postprocess import (
    decode_yolo_onnx,
    estimate_severity,
    nms_boxes,
    preprocess_letterbox,
)


def test_letterbox_preserves_aspect_ratio_and_shape() -> None:
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    lb = preprocess_letterbox(frame, input_size=416)
    assert lb.tensor.shape == (1, 3, 416, 416)
    assert lb.tensor.dtype == np.float32
    assert lb.pad_x == 0
    assert lb.pad_y == 52  # (416 - 312) // 2


def test_nms_suppresses_overlapping_boxes() -> None:
    boxes = np.array(
        [
            [10.0, 10.0, 60.0, 60.0],
            [12.0, 12.0, 62.0, 62.0],
            [200.0, 200.0, 260.0, 260.0],
        ],
        dtype=np.float32,
    )
    scores = np.array([0.92, 0.75, 0.85], dtype=np.float32)
    keep = nms_boxes(boxes, scores, iou_threshold=0.45)
    assert keep == [0, 2]


def test_decode_yolo_onnx_maps_back_to_original_coords() -> None:
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    lb = preprocess_letterbox(frame, input_size=416)

    # Ultralytics raw shape: (1, 5, 2) -> [cx, cy, w, h, conf]
    raw = np.zeros((1, 5, 2), dtype=np.float32)
    raw[0, :, 0] = [208.0, 208.0, 100.0, 100.0, 0.88]
    raw[0, :, 1] = [100.0, 100.0, 50.0, 50.0, 0.12]  # Below threshold

    dets = decode_yolo_onnx(raw, lb, conf_threshold=0.5, iou_threshold=0.45)
    assert len(dets) == 1
    x1, y1, x2, y2, conf = dets[0]
    assert abs(conf - 0.88) < 1e-4
    assert 240 <= x1 <= 246
    assert 160 <= y1 <= 166
    assert 394 <= x2 <= 400
    assert 314 <= y2 <= 320


def test_severity_levels() -> None:
    assert estimate_severity(0.005, 0.8) == "LOW"
    assert estimate_severity(0.025, 0.8) == "MEDIUM"
    assert estimate_severity(0.080, 0.9) == "HIGH"
